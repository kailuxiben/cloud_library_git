# app.py - 完整版（按角色分离仪表盘）
"""
云借阅图书管理系统
"""

from flask import Flask, render_template, request, redirect, url_for, flash, session, send_file
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta
from functools import wraps
import pandas as pd
import os
import webbrowser
import threading
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import text

# ==================== 初始化 ====================
app = Flask(__name__)
app.secret_key = 'your-secret-key-here-change-in-production'

# ==================== 数据库配置 ====================
DB_USERNAME = 'root'
DB_PASSWORD = '123456'  # ← 改成你的MySQL密码！！！
DB_HOST = 'localhost'
DB_PORT = '3306'
DB_NAME = 'cloud_library'

MYSQL_URI = f'mysql+pymysql://{DB_USERNAME}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}?charset=utf8mb4'


def get_database_uri():
    try:
        import pymysql
        conn = pymysql.connect(
            host=DB_HOST,
            user=DB_USERNAME,
            password=DB_PASSWORD,
            port=int(DB_PORT),
            database=DB_NAME,
            connect_timeout=5
        )
        conn.close()
        print('✅ MySQL连接成功')
        return MYSQL_URI
    except Exception as e:
        print(f'⚠️ 使用SQLite: {e}')
        return 'sqlite:///library.db'


app.config['SQLALCHEMY_DATABASE_URI'] = get_database_uri()
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ECHO'] = False

db = SQLAlchemy(app)


# ==================== 数据模型 ====================

class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    real_name = db.Column(db.String(50), nullable=False)
    gender = db.Column(db.String(10), default='')
    student_id = db.Column(db.String(30), default='')
    college = db.Column(db.String(100), default='')
    major = db.Column(db.String(100), default='')
    grade = db.Column(db.String(20), default='')
    birthday = db.Column(db.String(20), default='')
    phone = db.Column(db.String(20))
    role = db.Column(db.String(20), default='reader')
    status = db.Column(db.String(20), default='active')
    max_borrow = db.Column(db.Integer, default=5)
    borrowed_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.now)
    borrow_records = db.relationship('BorrowRecord', backref='user', lazy='dynamic')


class Book(db.Model):
    __tablename__ = 'books'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    isbn = db.Column(db.String(20), unique=True, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    author = db.Column(db.String(100), nullable=False)
    publisher = db.Column(db.String(100))
    category = db.Column(db.String(50))
    location = db.Column(db.String(50))
    total_count = db.Column(db.Integer, default=1)
    available_count = db.Column(db.Integer, default=1)
    borrow_count = db.Column(db.Integer, default=0)
    description = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    borrow_records = db.relationship('BorrowRecord', backref='book', lazy='dynamic')


class BorrowRecord(db.Model):
    __tablename__ = 'borrow_records'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    book_id = db.Column(db.Integer, db.ForeignKey('books.id'), nullable=False)
    borrow_date = db.Column(db.DateTime, default=datetime.now)
    due_date = db.Column(db.DateTime, nullable=False)
    return_date = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='borrowed')
    fine = db.Column(db.Float, default=0.0)
    renew_count = db.Column(db.Integer, default=0)
    operator = db.Column(db.String(50))


class OperationLog(db.Model):
    __tablename__ = 'operation_logs'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    username = db.Column(db.String(50))
    operation = db.Column(db.String(100))
    details = db.Column(db.Text)
    ip_address = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=datetime.now)


# ==================== 权限装饰器 ====================

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('请先登录', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)

    return decorated_function


def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user_id' not in session:
                flash('请先登录', 'warning')
                return redirect(url_for('login'))
            user = db.session.get(User, session['user_id'])
            if user.role not in roles:
                flash('权限不足', 'danger')
                return redirect(url_for('dashboard'))
            return f(*args, **kwargs)

        return decorated_function

    return decorator


# ==================== 辅助函数 ====================

def calculate_due_date(borrow_date, days=30):
    return borrow_date + timedelta(days=days)


def calculate_fine(due_date, return_date, daily_fine=0.5):
    if return_date and return_date > due_date:
        return (return_date - due_date).days * daily_fine
    return 0.0


def check_overdue_records():
    now = datetime.now()
    overdue_records = BorrowRecord.query.filter(
        BorrowRecord.status == 'borrowed',
        BorrowRecord.due_date < now
    ).all()
    for record in overdue_records:
        record.status = 'overdue'
    if overdue_records:
        db.session.commit()
    return len(overdue_records)


# ==================== 路由 - 首页和登录 ====================

@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        selected_role = request.form.get('role')

        user = User.query.filter_by(username=username).first()

        if user and check_password_hash(user.password, password):
            if user.role != selected_role:
                role_names = {'admin': '管理员', 'librarian': '馆员', 'reader': '普通读者'}
                flash(f'该账号不是{role_names.get(selected_role, selected_role)}', 'warning')
                return render_template('login.html')

            session['user_id'] = user.id
            session['username'] = user.username
            session['role'] = user.role
            session['real_name'] = user.real_name

            flash(f'欢迎回来，{user.real_name}！', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('用户名或密码错误', 'danger')

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('已登出', 'info')
    return redirect(url_for('login'))


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
        real_name = request.form.get('real_name')
        gender = request.form.get('gender', '')
        student_id = request.form.get('student_id', '')
        college = request.form.get('college', '')
        major = request.form.get('major', '')
        grade = request.form.get('grade', '')
        birthday = request.form.get('birthday', '')
        phone = request.form.get('phone')

        if not all([username, password, real_name]):
            flash('请填写完整信息', 'danger')
            return render_template('register.html')
        if password != confirm_password:
            flash('两次密码不一致', 'danger')
            return render_template('register.html')
        if User.query.filter_by(username=username).first():
            flash('用户名已存在', 'danger')
            return render_template('register.html')
        if student_id and User.query.filter_by(student_id=student_id).first():
            flash('学号已被注册', 'danger')
            return render_template('register.html')

        user = User(
            username=username,
            password=generate_password_hash(password),
            real_name=real_name,
            gender=gender,
            student_id=student_id,
            college=college,
            major=major,
            grade=grade,
            birthday=birthday,
            phone=phone,
            role='reader',
            status='active'
        )
        db.session.add(user)
        db.session.commit()
        flash('注册成功，请登录', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')


# ==================== 忘记密码 ====================

@app.route('/forgot_password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        real_name = request.form.get('real_name')
        student_id = request.form.get('student_id')
        birthday = request.form.get('birthday')

        user = User.query.filter_by(
            real_name=real_name,
            student_id=student_id,
            birthday=birthday
        ).first()

        if user:
            session['reset_user_id'] = user.id
            flash('身份验证通过，请设置新密码', 'success')
            return redirect(url_for('reset_password'))
        else:
            flash('姓名、学号、生日不匹配，请重新输入', 'danger')

    return render_template('forgot_password.html')


@app.route('/reset_password', methods=['GET', 'POST'])
def reset_password():
    if 'reset_user_id' not in session:
        flash('请先进行身份验证', 'warning')
        return redirect(url_for('forgot_password'))

    if request.method == 'POST':
        new_password = request.form.get('new_password')
        confirm_password = request.form.get('confirm_password')

        if not new_password or len(new_password) < 6:
            flash('密码长度不能少于6位', 'danger')
            return render_template('reset_password.html')

        if new_password != confirm_password:
            flash('两次密码不一致', 'danger')
            return render_template('reset_password.html')

        user = db.session.get(User, session['reset_user_id'])
        if user:
            user.password = generate_password_hash(new_password)
            db.session.commit()
            session.pop('reset_user_id', None)
            flash('密码重置成功，请用新密码登录', 'success')
            return redirect(url_for('login'))

    return render_template('reset_password.html')


# ==================== 个人信息 ====================

@app.route('/profile')
@login_required
def profile():
    user = db.session.get(User, session['user_id'])
    return render_template('profile.html', user=user)


@app.route('/profile/edit', methods=['GET', 'POST'])
@login_required
def profile_edit():
    user = db.session.get(User, session['user_id'])

    if request.method == 'POST':
        user.real_name = request.form.get('real_name')
        user.gender = request.form.get('gender', '')
        user.student_id = request.form.get('student_id', '')
        user.college = request.form.get('college', '')
        user.major = request.form.get('major', '')
        user.grade = request.form.get('grade', '')
        user.birthday = request.form.get('birthday', '')
        user.phone = request.form.get('phone')

        db.session.commit()
        flash('个人信息已更新', 'success')
        return redirect(url_for('profile'))

    return render_template('profile_edit.html', user=user)


# ==================== 路由 - 仪表盘（按角色分离） ====================

@app.route('/dashboard')
@login_required
def dashboard():
    check_overdue_records()
    user = db.session.get(User, session['user_id'])
    role = session.get('role')

    if role == 'reader':
        # ========== 读者仪表盘：只看自己的数据 ==========
        my_borrowed = BorrowRecord.query.filter_by(user_id=user.id, status='borrowed').count()
        my_overdue = BorrowRecord.query.filter_by(user_id=user.id, status='overdue').count()
        my_records = BorrowRecord.query.filter_by(user_id=user.id).order_by(
            BorrowRecord.borrow_date.desc()
        ).limit(10).all()
        popular_books = Book.query.order_by(Book.borrow_count.desc()).limit(10).all()

        return render_template('dashboard.html',
                               role='reader',
                               my_borrowed=my_borrowed,
                               my_overdue=my_overdue,
                               my_records=my_records,
                               popular_books=popular_books,
                               now=datetime.now())

    else:
        # ========== 管理员/馆员仪表盘：全局统计数据 ==========
        total_books = Book.query.count()
        total_users = User.query.filter_by(role='reader').count()
        total_borrowed = BorrowRecord.query.filter_by(status='borrowed').count()
        total_overdue = BorrowRecord.query.filter_by(status='overdue').count()
        recent_records = BorrowRecord.query.order_by(BorrowRecord.borrow_date.desc()).limit(10).all()
        popular_books = Book.query.order_by(Book.borrow_count.desc()).limit(10).all()

        return render_template('dashboard.html',
                               role=role,
                               total_books=total_books,
                               total_users=total_users,
                               total_borrowed=total_borrowed,
                               total_overdue=total_overdue,
                               recent_records=recent_records,
                               popular_books=popular_books,
                               now=datetime.now())


# ==================== 路由 - 图书管理 ====================

@app.route('/books')
@login_required
def book_list():
    page = request.args.get('page', 1, type=int)
    per_page = 20
    keyword = request.args.get('keyword', '')
    category = request.args.get('category', '')
    query = Book.query
    if keyword:
        query = query.filter(
            db.or_(
                Book.title.like(f'%{keyword}%'),
                Book.author.like(f'%{keyword}%'),
                Book.isbn.like(f'%{keyword}%'),
                Book.publisher.like(f'%{keyword}%')
            )
        )
    if category:
        query = query.filter_by(category=category)
    pagination = query.order_by(Book.id.desc()).paginate(page=page, per_page=per_page, error_out=False)
    books = pagination.items
    categories = db.session.query(Book.category).distinct().all()
    categories = [c[0] for c in categories if c[0]]
    return render_template('books.html',
                           books=books,
                           pagination=pagination,
                           keyword=keyword,
                           category=category,
                           categories=categories)


@app.route('/book/add', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'librarian')
def book_add():
    if request.method == 'POST':
        isbn = request.form.get('isbn')
        title = request.form.get('title')
        author = request.form.get('author')
        publisher = request.form.get('publisher')
        category = request.form.get('category')
        location = request.form.get('location')
        total_count = request.form.get('total_count', 1, type=int)
        description = request.form.get('description')

        if not all([isbn, title, author]):
            flash('ISBN、书名、作者为必填项', 'danger')
            return render_template('book_add.html')
        if Book.query.filter_by(isbn=isbn).first():
            flash('ISBN已存在', 'danger')
            return render_template('book_add.html')

        book = Book(
            isbn=isbn,
            title=title,
            author=author,
            publisher=publisher,
            category=category,
            location=location,
            total_count=total_count,
            available_count=total_count,
            description=description
        )
        db.session.add(book)
        db.session.commit()
        flash(f'图书《{title}》添加成功', 'success')
        return redirect(url_for('book_list'))
    return render_template('book_add.html')


@app.route('/book/edit/<int:book_id>', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'librarian')
def book_edit(book_id):
    book = db.session.get(Book, book_id)
    if request.method == 'POST':
        book.title = request.form.get('title')
        book.author = request.form.get('author')
        book.publisher = request.form.get('publisher')
        book.category = request.form.get('category')
        book.location = request.form.get('location')
        book.description = request.form.get('description')

        new_total = request.form.get('total_count', type=int)
        if new_total and new_total >= book.total_count:
            book.available_count += (new_total - book.total_count)
            book.total_count = new_total
        elif new_total:
            flash('新总数不能小于当前总数', 'danger')
            return render_template('book_edit.html', book=book)

        db.session.commit()
        flash(f'图书《{book.title}》更新成功', 'success')
        return redirect(url_for('book_list'))
    return render_template('book_edit.html', book=book)


@app.route('/book/delete/<int:book_id>', methods=['POST'])
@login_required
@role_required('admin')
def book_delete(book_id):
    book = db.session.get(Book, book_id)
    borrowed = BorrowRecord.query.filter_by(book_id=book_id, status='borrowed').count()
    if borrowed > 0:
        flash(f'图书《{book.title}》有{borrowed}本未归还，无法删除', 'danger')
        return redirect(url_for('book_list'))

    title = book.title
    db.session.delete(book)
    db.session.commit()
    flash(f'图书《{title}》已删除', 'success')
    return redirect(url_for('book_list'))


@app.route('/book/import', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'librarian')
def book_import():
    if request.method == 'POST':
        file = request.files.get('file')
        if not file:
            flash('请选择文件', 'danger')
            return render_template('book_import.html')
        if not file.filename.endswith(('.xlsx', '.xls')):
            flash('请上传Excel文件', 'danger')
            return render_template('book_import.html')

        try:
            df = pd.read_excel(file)
            required_cols = ['isbn', 'title', 'author']
            for col in required_cols:
                if col not in df.columns:
                    flash(f'Excel缺少必要列：{col}', 'danger')
                    return render_template('book_import.html')

            success_count = 0
            for idx, row in df.iterrows():
                try:
                    isbn = str(row['isbn']).strip()
                    title = str(row['title']).strip()
                    author = str(row['author']).strip()
                    publisher = str(row.get('publisher', '')).strip() if pd.notna(row.get('publisher')) else ''
                    category = str(row.get('category', '')).strip() if pd.notna(row.get('category')) else ''
                    location = str(row.get('location', '')).strip() if pd.notna(row.get('location')) else ''
                    total_count = int(row.get('total_count', 1)) if pd.notna(row.get('total_count')) else 1

                    if not all([isbn, title, author]):
                        continue
                    if Book.query.filter_by(isbn=isbn).first():
                        continue

                    book = Book(
                        isbn=isbn,
                        title=title,
                        author=author,
                        publisher=publisher,
                        category=category,
                        location=location,
                        total_count=total_count,
                        available_count=total_count
                    )
                    db.session.add(book)
                    success_count += 1
                except:
                    pass

            db.session.commit()
            flash(f'导入完成：成功 {success_count} 条', 'success')
            return redirect(url_for('book_list'))
        except Exception as e:
            flash(f'导入失败：{str(e)}', 'danger')
    return render_template('book_import.html')


@app.route('/book/export')
@login_required
@role_required('admin', 'librarian')
def book_export():
    books = Book.query.all()
    data = []
    for book in books:
        data.append({
            'ISBN': book.isbn,
            '书名': book.title,
            '作者': book.author,
            '出版社': book.publisher,
            '分类': book.category,
            '馆藏位置': book.location,
            '总数量': book.total_count,
            '可借数量': book.available_count,
            '借阅次数': book.borrow_count
        })
    df = pd.DataFrame(data)
    filename = f'图书导出_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
    filepath = os.path.join('temp', filename)
    os.makedirs('temp', exist_ok=True)
    df.to_excel(filepath, index=False, engine='openpyxl')
    return send_file(filepath, as_attachment=True, download_name=filename)


# ==================== 路由 - 读者管理 ====================

@app.route('/users')
@login_required
@role_required('admin', 'librarian')
def user_list():
    page = request.args.get('page', 1, type=int)
    per_page = 20
    keyword = request.args.get('keyword', '')
    query = User.query.filter_by(role='reader')
    if keyword:
        query = query.filter(
            db.or_(
                User.username.like(f'%{keyword}%'),
                User.real_name.like(f'%{keyword}%'),
                User.phone.like(f'%{keyword}%')
            )
        )
    pagination = query.order_by(User.id.desc()).paginate(page=page, per_page=per_page, error_out=False)
    users = pagination.items
    return render_template('users.html', users=users, pagination=pagination, keyword=keyword)


@app.route('/user/edit/<int:user_id>', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'librarian')
def user_edit(user_id):
    user = db.session.get(User, user_id)
    if user.role != 'reader':
        flash('只能编辑读者账户', 'danger')
        return redirect(url_for('user_list'))

    if request.method == 'POST':
        user.real_name = request.form.get('real_name')
        user.gender = request.form.get('gender', '')
        user.student_id = request.form.get('student_id', '')
        user.college = request.form.get('college', '')
        user.major = request.form.get('major', '')
        user.grade = request.form.get('grade', '')
        user.birthday = request.form.get('birthday', '')
        user.phone = request.form.get('phone')
        user.status = request.form.get('status')
        user.max_borrow = request.form.get('max_borrow', 5, type=int)
        db.session.commit()
        flash(f'读者 {user.real_name} 信息已更新', 'success')
        return redirect(url_for('user_list'))
    return render_template('user_edit.html', user=user)


@app.route('/user/toggle/<int:user_id>', methods=['POST'])
@login_required
@role_required('admin')
def user_toggle(user_id):
    user = db.session.get(User, user_id)
    if user.role == 'admin':
        flash('不能操作管理员账户', 'danger')
        return redirect(url_for('user_list'))
    user.status = 'frozen' if user.status == 'active' else 'active'
    db.session.commit()
    flash(f'读者 {user.real_name} 已{"冻结" if user.status == "frozen" else "解冻"}', 'success')
    return redirect(url_for('user_list'))


# ==================== 路由 - 借还书管理 ====================

@app.route('/borrow', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'librarian')
def borrow():
    if request.method == 'POST':
        user_id = request.form.get('user_id', type=int)
        book_id = request.form.get('book_id', type=int)
        days = request.form.get('days', 30, type=int)

        user = db.session.get(User, user_id)
        book = db.session.get(Book, book_id)

        if not user or not book:
            flash('读者或图书不存在', 'danger')
            return redirect(url_for('borrow'))
        if user.status != 'active':
            flash(f'读者 {user.real_name} 账户已被冻结', 'danger')
            return redirect(url_for('borrow'))

        borrowed_count = BorrowRecord.query.filter_by(user_id=user_id, status='borrowed').count()
        if borrowed_count >= user.max_borrow:
            flash(f'读者已达到最大借阅数量（{user.max_borrow}本）', 'danger')
            return redirect(url_for('borrow'))

        available = Book.query.with_for_update().filter_by(id=book_id).first().available_count
        if available <= 0:
            flash(f'图书《{book.title}》已全部借出', 'danger')
            return redirect(url_for('borrow'))

        borrow_date = datetime.now()
        due_date = calculate_due_date(borrow_date, days)
        record = BorrowRecord(
            user_id=user_id,
            book_id=book_id,
            borrow_date=borrow_date,
            due_date=due_date,
            operator=session.get('username', '')
        )
        db.session.add(record)
        book.available_count -= 1
        book.borrow_count += 1
        user.borrowed_count += 1
        db.session.commit()
        flash(f'借书成功：{user.real_name} 借阅《{book.title}》', 'success')
        return redirect(url_for('borrow_list'))

    users = User.query.filter_by(role='reader', status='active').all()
    books = Book.query.filter(Book.available_count > 0).all()
    return render_template('borrow.html', users=users, books=books)


@app.route('/return_book', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'librarian')
def return_book():
    if request.method == 'POST':
        record_id = request.form.get('record_id', type=int)
        record = db.session.get(BorrowRecord, record_id)
        if not record:
            flash('借阅记录不存在', 'danger')
            return redirect(url_for('return_book'))
        if record.status == 'returned':
            flash('该书已归还', 'warning')
            return redirect(url_for('borrow_list'))

        return_date = datetime.now()
        fine = calculate_fine(record.due_date, return_date)
        record.return_date = return_date
        record.status = 'returned'
        record.fine = fine

        book = db.session.get(Book, record.book_id)
        if book:
            book.available_count += 1
        user = db.session.get(User, record.user_id)
        if user and user.borrowed_count > 0:
            user.borrowed_count -= 1

        db.session.commit()
        if fine > 0:
            flash(f'还书成功，逾期罚款 {fine:.2f} 元', 'warning')
        else:
            flash('还书成功', 'success')
        return redirect(url_for('borrow_list'))

    active_records = BorrowRecord.query.filter_by(status='borrowed').order_by(BorrowRecord.due_date).all()
    return render_template('return_book.html', active_records=active_records, now=datetime.now())


@app.route('/renew/<int:record_id>', methods=['POST'])
@login_required
@role_required('admin', 'librarian')
def renew(record_id):
    record = db.session.get(BorrowRecord, record_id)
    if record.status == 'returned':
        flash('该书已归还，无法续借', 'warning')
        return redirect(url_for('borrow_list'))
    if record.renew_count >= 2:
        flash('已达到最大续借次数（2次）', 'warning')
        return redirect(url_for('borrow_list'))

    record.due_date += timedelta(days=30)
    record.renew_count += 1
    db.session.commit()
    flash(f'续借成功，新应还日期：{record.due_date.strftime("%Y-%m-%d")}', 'success')
    return redirect(url_for('borrow_list'))


# ==================== 路由 - 借阅记录 ====================

@app.route('/borrow_records')
@login_required
def borrow_list():
    page = request.args.get('page', 1, type=int)
    per_page = 20
    status_filter = request.args.get('status', '')
    query = BorrowRecord.query

    # 读者只能看自己的记录
    if session.get('role') == 'reader':
        query = query.filter_by(user_id=session['user_id'])

    if status_filter:
        query = query.filter_by(status=status_filter)

    pagination = query.order_by(BorrowRecord.borrow_date.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    records = pagination.items
    return render_template('borrow_records.html',
                           records=records,
                           pagination=pagination,
                           status_filter=status_filter)


# ==================== 路由 - 统计分析 ====================

@app.route('/statistics')
@login_required
@role_required('admin', 'librarian')
def statistics():
    today = datetime.now().date()
    today_start = datetime(today.year, today.month, today.day)
    today_end = today_start + timedelta(days=1)
    today_borrow = BorrowRecord.query.filter(
        BorrowRecord.borrow_date >= today_start,
        BorrowRecord.borrow_date < today_end
    ).count()
    today_return = BorrowRecord.query.filter(
        BorrowRecord.return_date >= today_start,
        BorrowRecord.return_date < today_end
    ).count()
    month_start = datetime(today.year, today.month, 1)
    month_borrow = BorrowRecord.query.filter(
        BorrowRecord.borrow_date >= month_start,
        BorrowRecord.borrow_date < today_end
    ).count()
    category_stats = db.session.query(
        Book.category,
        db.func.count(Book.id).label('count'),
        db.func.sum(Book.borrow_count).label('borrow_total')
    ).group_by(Book.category).all()
    reader_ranking = db.session.query(
        User.id,
        User.real_name,
        db.func.count(BorrowRecord.id).label('borrow_times')
    ).join(BorrowRecord, User.id == BorrowRecord.user_id) \
        .filter(User.role == 'reader') \
        .group_by(User.id, User.real_name) \
        .order_by(db.func.count(BorrowRecord.id).desc()) \
        .limit(10).all()
    book_ranking = Book.query.order_by(Book.borrow_count.desc()).limit(10).all()
    return render_template('statistics.html',
                           today_borrow=today_borrow,
                           today_return=today_return,
                           month_borrow=month_borrow,
                           category_stats=category_stats,
                           reader_ranking=reader_ranking,
                           book_ranking=book_ranking)


# ==================== 路由 - 操作日志 ====================

@app.route('/logs')
@login_required
@role_required('admin')
def logs():
    page = request.args.get('page', 1, type=int)
    per_page = 30
    pagination = OperationLog.query.order_by(OperationLog.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    logs = pagination.items
    return render_template('logs.html', logs=logs, pagination=pagination)


@app.route('/favicon.ico')
def favicon():
    return '', 204


# ==================== 初始化数据库 ====================

def init_db():
    """初始化数据库"""
    db.create_all()
    print('✅ 所有表已创建')

    # 创建索引
    try:
        db.session.execute(text("CREATE INDEX idx_books_title ON books(title)"))
        db.session.execute(text("CREATE INDEX idx_books_isbn ON books(isbn)"))
        db.session.execute(text("CREATE INDEX idx_borrow_status ON borrow_records(status)"))
        db.session.execute(text("CREATE INDEX idx_users_student_id ON users(student_id)"))
        db.session.commit()
    except Exception as e:
        print(f'⚠️ 索引创建跳过: {e}')

    # 创建默认账号
    if not User.query.filter_by(role='admin').first():
        admin = User(
            username='admin',
            password=generate_password_hash('admin123'),
            real_name='系统管理员',
            gender='',
            student_id='',
            college='',
            major='',
            grade='',
            birthday='',
            phone='',
            role='admin',
            status='active',
            max_borrow=999
        )
        db.session.add(admin)
        db.session.commit()
        print('✅ 管理员已创建')

    if not User.query.filter_by(username='librarian1').first():
        librarian = User(
            username='librarian1',
            password=generate_password_hash('lib123'),
            real_name='李馆员',
            gender='女',
            student_id='',
            college='图书馆',
            major='',
            grade='',
            birthday='',
            phone='',
            role='librarian',
            status='active',
            max_borrow=999
        )
        db.session.add(librarian)
        db.session.commit()
        print('✅ 馆员已创建')

    if Book.query.count() == 0:
        test_books = [
            Book(isbn='978-7-111-12345-6', title='Python从入门到实践', author='Eric Matthes',
                 publisher='人民邮电出版社', category='计算机', total_count=3, available_count=3),
            Book(isbn='978-7-121-34567-8', title='Java核心技术', author='Cay S. Horstmann',
                 publisher='电子工业出版社', category='计算机', total_count=2, available_count=2),
            Book(isbn='978-7-302-45678-9', title='数据结构与算法', author='邓俊辉',
                 publisher='清华大学出版社', category='计算机', total_count=2, available_count=2),
        ]
        db.session.add_all(test_books)
        db.session.commit()
        print('✅ 测试图书已创建')

    if not User.query.filter_by(username='reader1').first():
        reader = User(
            username='reader1',
            password=generate_password_hash('reader123'),
            real_name='张三',
            gender='男',
            student_id='2024001',
            college='计算机学院',
            major='计算机科学与技术',
            grade='2024级',
            birthday='2000-01-01',
            phone='13800138001',
            role='reader',
            status='active'
        )
        db.session.add(reader)
        db.session.commit()
        print('✅ 测试读者已创建')

    print('🎉 初始化完成！')


def open_browser():
    import time
    time.sleep(1)
    webbrowser.open('http://localhost:5000')


# ==================== 启动 ====================

if __name__ == '__main__':
    with app.app_context():
        init_db()

    threading.Thread(target=open_browser, daemon=True).start()

    print('=' * 40)
    print('🚀 云借阅图书管理系统')
    print('📍 http://localhost:5000')
    print('👤 管理员: admin / admin123')
    print('📚 馆员: librarian1 / lib123')
    print('📖 读者: reader1 / reader123')
    print('=' * 40)

    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)