from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
from flask_jwt_extended import JWTManager, create_access_token, jwt_required, get_jwt_identity
import oracledb
import hashlib
import qrcode
import time
import uuid
import io
import base64

oracledb.init_oracle_client(lib_dir=r"C:\oracle\instantclient\instantclient_23_0")

app = Flask(__name__)
CORS(app)
app.config['JWT_SECRET_KEY'] = 'smartattendance2026'
jwt = JWTManager(app)

qr_store = {}

def get_db_connection():
    connection = oracledb.connect(
        user="system",
        password="admin",
        dsn="localhost/XE"
    )
    return connection

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

@app.route('/')
def home():
    return "Smart Attendance Backend is Running!"

@app.route('/register/student', methods=['POST'])
def register_student():
    import re
    data = request.get_json()
    name = data['student_name']
    email = data['email']
    password = hash_password(data['password'])
    roll = data['student_reg_id']

    # Validate Student ID format: YYYY-S-DD-RRR
    pattern = r'^\d{4}-\d{1,2}-\d{2,3}-\d{1,4}$'
    if not re.match(pattern, roll):
        return jsonify({"error": "Invalid Student ID format! Use: YEAR-SEMESTER-DEPTCODE-ROLL"}), 400
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO students (student_id, student_name, email, password, student_reg_id) VALUES (student_seq.NEXTVAL, :1, :2, :3, :4)",
            (name, email, password, roll)
        )
        conn.commit()
        return jsonify({"message": "Student registered successfully!"}), 201
    except Exception as e:
        return jsonify({"error": str(e)}), 400

@app.route('/register/teacher', methods=['POST'])
def register_teacher():
    data = request.get_json()
    name = data['teacher_name']
    email = data['email']
    password = hash_password(data['password'])
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO teachers (teacher_id, teacher_name, email, password) VALUES (teacher_seq.NEXTVAL, :1, :2, :3)",
            (name, email, password)
        )
        conn.commit()
        return jsonify({"message": "Teacher registered successfully!"}), 201
    except Exception as e:
        return jsonify({"error": str(e)}), 400

@app.route('/login/student', methods=['POST'])
def login_student():
    data = request.get_json()
    email = data['email']
    password = hash_password(data['password'])
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT student_id, student_name FROM students WHERE email=:1 AND password=:2",
            (email, password)
        )
        student = cursor.fetchone()
        if student:
            token = create_access_token(identity=str(student[0]))
            return jsonify({"message": "Login successful!", "token": token, "student_name": student[1]}), 200
        else:
            return jsonify({"error": "Invalid email or password!"}), 401
    except Exception as e:
        return jsonify({"error": str(e)}), 400

@app.route('/login/teacher', methods=['POST'])
def login_teacher():
    data = request.get_json()
    email = data['email']
    password = hash_password(data['password'])
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT teacher_id, teacher_name FROM teachers WHERE email=:1 AND password=:2",
            (email, password)
        )
        teacher = cursor.fetchone()
        if teacher:
            token = create_access_token(identity=str(teacher[0]))
            return jsonify({"message": "Login successful!", "token": token, "teacher_name": teacher[1]}), 200
        else:
            return jsonify({"error": "Invalid email or password!"}), 401
    except Exception as e:
        return jsonify({"error": str(e)}), 400

@app.route('/generate-qr/<int:course_id>', methods=['GET'])
@jwt_required()
def generate_qr(course_id):
    try:
        token = str(uuid.uuid4())
        expiry = time.time() + 60
        qr_store[token] = {"course_id": course_id, "expiry": expiry}
        qr_data = f"http://127.0.0.1:5000/mark-attendance/{token}"
        qr = qrcode.make(qr_data)
        img_io = io.BytesIO()
        qr.save(img_io, 'PNG')
        img_io.seek(0)
        qr_base64 = base64.b64encode(img_io.getvalue()).decode('utf-8')
        return jsonify({"message": "QR Code generated!", "token": token, "expires_in": "60 seconds", "qr_image": qr_base64})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route('/mark-attendance/<string:token>', methods=['GET'])
@jwt_required()
def mark_attendance(token):
    try:
        # Check if token exists
        if token not in qr_store:
            return jsonify({"error": "Invalid QR Code!"}), 400

        # Check if token is expired
        if time.time() > qr_store[token]['expiry']:
            del qr_store[token]
            return jsonify({"error": "QR Code has expired! Ask teacher to generate a new one."}), 400

        # Get student id from JWT token
        student_id = get_jwt_identity()
        course_id = qr_store[token]['course_id']

        conn = get_db_connection()
        cursor = conn.cursor()

        # Check if already marked
        cursor.execute(
            "SELECT * FROM attendance WHERE student_id=:1 AND course_id=:2 AND TRUNC(date_time)=TRUNC(SYSDATE)",
            (student_id, course_id)
        )
        already_marked = cursor.fetchone()

        if already_marked:
            return jsonify({"error": "Attendance already marked for today!"}), 400

        # Get next attendance id
        cursor.execute("SELECT attendance_seq.NEXTVAL FROM dual")
        attendance_id = cursor.fetchone()[0]

        # Mark attendance
        cursor.execute(
            "INSERT INTO attendance (attendance_id, student_id, course_id, status) VALUES (:1, :2, :3, 'Present')",
            (attendance_id, student_id, course_id)
        )
        conn.commit()

        return jsonify({"message": "Attendance marked successfully!"}), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 400
    
# ---- VIEW ATTENDANCE BY COURSE (Teacher) ----
@app.route('/attendance/<int:course_id>', methods=['GET'])
@jwt_required()
def get_attendance(course_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """SELECT s.student_name, s.student_reg_id, a.date_time, a.status 
               FROM attendance a 
               JOIN students s ON a.student_id = s.student_id 
               WHERE a.course_id = :1 
               ORDER BY a.date_time DESC""",
            (course_id,)
        )
        rows = cursor.fetchall()
        attendance_list = []
        for row in rows:
            attendance_list.append({
                "student_name": row[0],
                "student_reg_id": row[1],
                "date_time": str(row[2]),
                "status": row[3]
            })
        return jsonify({"attendance": attendance_list}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400

# ---- VIEW MY ATTENDANCE (Student) ----
@app.route('/my-attendance', methods=['GET'])
@jwt_required()
def my_attendance():
    try:
        student_id = get_jwt_identity()
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """SELECT c.course_name, a.date_time, a.status 
               FROM attendance a 
               JOIN courses c ON a.course_id = c.course_id 
               WHERE a.student_id = :1 
               ORDER BY a.date_time DESC""",
            (student_id,)
        )
        rows = cursor.fetchall()
        attendance_list = []
        for row in rows:
            attendance_list.append({
                "course_name": row[0],
                "date_time": str(row[1]),
                "status": row[2]
            })
        return jsonify({"my_attendance": attendance_list}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


# ---- GET ALL STUDENTS (Admin) ----
@app.route('/admin/students', methods=['GET'])
@jwt_required()
def get_students():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT student_id, student_name, email, student_reg_id FROM students")
        rows = cursor.fetchall()
        students = []
        for row in rows:
            students.append({
                "student_id": row[0],
                "student_name": row[1],
                "email": row[2],
                "student_reg_id": row[3]
            })
        return jsonify({"students": students}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400

# ---- GET ALL TEACHERS (Admin) ----
@app.route('/admin/teachers', methods=['GET'])
@jwt_required()
def get_teachers():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT teacher_id, teacher_name, email FROM teachers")
        rows = cursor.fetchall()
        teachers = []
        for row in rows:
            teachers.append({
                "teacher_id": row[0],
                "teacher_name": row[1],
                "email": row[2]
            })
        return jsonify({"teachers": teachers}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400

# ---- ADD COURSE (Admin) ----
@app.route('/admin/add-course', methods=['POST'])
@jwt_required()
def add_course():
    data = request.get_json()
    course_name = data['course_name']
    teacher_id = data['teacher_id']
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT course_seq.NEXTVAL FROM dual")
        course_id = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO courses (course_id, course_name, teacher_id) VALUES (:1, :2, :3)",
            (course_id, course_name, teacher_id)
        )
        conn.commit()
        return jsonify({"message": "Course added successfully!"}), 201
    except Exception as e:
        return jsonify({"error": str(e)}), 400

# ---- GET ALL COURSES (Admin) ----
@app.route('/admin/courses', methods=['GET'])
@jwt_required()
def get_courses():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT c.course_id, c.course_name, t.teacher_name 
            FROM courses c 
            JOIN teachers t ON c.teacher_id = t.teacher_id
        """)
        rows = cursor.fetchall()
        courses = []
        for row in rows:
            courses.append({
                "course_id": row[0],
                "course_name": row[1],
                "teacher_name": row[2]
            })
        return jsonify({"courses": courses}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0')