
from flask import Flask, render_template, request, redirect, url_for, flash
import sqlite3
from datetime import date
from pathlib import Path

app = Flask(__name__)
app.secret_key = "smartattend-demo-key"

DATABASE = str(Path(__file__).resolve().parent / "smartattend.db")


# DATABASE CONNECTION
def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# CREATE DATABASE TABLES
def init_db():
    conn = get_db_connection()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            roll_no TEXT UNIQUE NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            attendance_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Present',
            FOREIGN KEY (student_id) REFERENCES students(id),
            UNIQUE(student_id, attendance_date)
        )
    """)

    conn.commit()
    conn.close()


# DASHBOARD
@app.route("/")
def index():

    conn = get_db_connection()
    today = date.today().isoformat()

    total_students = conn.execute(
        "SELECT COUNT(*) AS total FROM students"
    ).fetchone()["total"]

    today_attendance = conn.execute("""
        SELECT COUNT(*) AS total
        FROM attendance
        WHERE attendance_date = ?
        AND status = 'Present'
    """, (today,)).fetchone()["total"]

    recent_records = conn.execute("""
        SELECT students.name,
               students.roll_no,
               attendance.attendance_date,
               attendance.status
        FROM attendance
        JOIN students ON students.id = attendance.student_id
        ORDER BY attendance.id DESC
        LIMIT 8
    """).fetchall()

    conn.close()

    return render_template(
        "index.html",
        total_students=total_students,
        today_attendance=today_attendance,
        recent_records=recent_records
    )


# STUDENT REGISTRATION AND SEARCH
@app.route("/students", methods=["GET", "POST"])
def students():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        roll_no = request.form.get("roll_no", "").strip()

        if not name or not roll_no:
            flash("Please enter student name and roll number.")
            return redirect(url_for("students"))

        conn = get_db_connection()

        try:
            conn.execute("""
                INSERT INTO students (name, roll_no)
                VALUES (?, ?)
            """, (name, roll_no))

            conn.commit()
            flash("Student registered successfully!")

        except sqlite3.IntegrityError:
            flash("This roll number already exists.")

        finally:
            conn.close()

        return redirect(url_for("students"))

    search_query = request.args.get("q", "").strip()

    conn = get_db_connection()

    total_sessions = conn.execute("""
        SELECT COUNT(DISTINCT attendance_date) AS total
        FROM attendance
    """).fetchone()["total"]

    query = """
        SELECT
            students.id,
            students.name,
            students.roll_no,

            COALESCE(
                SUM(CASE WHEN attendance.status = 'Present'
                    THEN 1 ELSE 0 END), 0
            ) AS present_days,

            CASE
                WHEN ? = 0 THEN 0
                ELSE ROUND(
                    100.0 * COALESCE(
                        SUM(CASE WHEN attendance.status = 'Present'
                        THEN 1 ELSE 0 END), 0
                    ) / ?, 1
                )
            END AS attendance_percentage

        FROM students

        LEFT JOIN attendance
        ON students.id = attendance.student_id
    """

    params = [total_sessions, total_sessions]

    if search_query:
        query += """
            WHERE students.name LIKE ? COLLATE NOCASE
            OR students.roll_no LIKE ? COLLATE NOCASE
        """
        params.extend([
            f"%{search_query}%",
            f"%{search_query}%"
        ])

    query += """
        GROUP BY students.id
        ORDER BY students.id ASC
    """

    student_list = conn.execute(query, params).fetchall()

    conn.close()

    return render_template(
        "students.html",
        students=student_list,
        search_query=search_query,
        total_sessions=total_sessions
    )


# DATE-WISE ATTENDANCE REPORT
@app.route("/attendance")
def attendance():

    today = date.today()

    selected_date_text = request.args.get(
        "date", today.isoformat()
    )

    try:
        selected_date = date.fromisoformat(selected_date_text)

        if selected_date > today:
            raise ValueError

    except ValueError:
        flash("Please select a valid date.")
        selected_date = today

    selected_date_text = selected_date.isoformat()

    conn = get_db_connection()

    student_list = conn.execute("""
        SELECT
            students.id,
            students.name,
            students.roll_no,
            attendance.status

        FROM students

        LEFT JOIN attendance
        ON students.id = attendance.student_id
        AND attendance.attendance_date = ?

        ORDER BY students.id ASC

    """, (selected_date_text,)).fetchall()

    present_count = sum(
        1 for student in student_list
        if student["status"] == "Present"
    )

    absent_count = sum(
        1 for student in student_list
        if student["status"] == "Absent"
    )

    pending_count = sum(
        1 for student in student_list
        if student["status"] is None
    )

    conn.close()

    return render_template(
        "attendance.html",
        students=student_list,
        today=today.isoformat(),
        selected_date=selected_date_text,
        present_count=present_count,
        absent_count=absent_count,
        pending_count=pending_count
    )


# MARK OR UPDATE ATTENDANCE
@app.route("/mark/<int:student_id>", methods=["POST"])
def mark_attendance(student_id):

    status = request.form.get("status", "").strip()

    selected_date_text = request.form.get(
        "attendance_date", date.today().isoformat()
    )

    try:
        selected_date = date.fromisoformat(selected_date_text)

        if selected_date > date.today():
            raise ValueError

    except ValueError:
        flash("Invalid attendance date.")
        return redirect(url_for("attendance"))

    if status not in ["Present", "Absent"]:
        flash("Invalid attendance status.")
        return redirect(url_for(
            "attendance", date=selected_date_text
        ))

    conn = get_db_connection()

    student = conn.execute("""
        SELECT id FROM students WHERE id = ?
    """, (student_id,)).fetchone()

    if student is None:
        flash("Student not found.")

    else:

        existing = conn.execute("""
            SELECT id FROM attendance
            WHERE student_id = ?
            AND attendance_date = ?
        """, (student_id, selected_date_text)).fetchone()

        if existing:

            conn.execute("""
                UPDATE attendance
                SET status = ?
                WHERE student_id = ?
                AND attendance_date = ?
            """, (status, student_id, selected_date_text))

        else:

            conn.execute("""
                INSERT INTO attendance
                (student_id, attendance_date, status)
                VALUES (?, ?, ?)
            """, (student_id, selected_date_text, status))

        conn.commit()
        flash(f"Attendance updated: {status}")

    conn.close()

    return redirect(url_for(
        "attendance", date=selected_date_text
    ))


# RUN APPLICATION
if __name__ == "__main__":
    init_db()
    app.run(debug=True)
# Initialize database
init_db()

# Run application locally
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)