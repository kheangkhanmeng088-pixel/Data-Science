"""Run:  py server.py   then open http://127.0.0.1:5000"""
import getpass
from pathlib import Path

import pymysql
from flask import Flask, jsonify, request, send_file

ORIGINAL_ROWS = 151445  # CSV records are protected from deletion
PASSWORD = getpass.getpass("MySQL password: ")
app = Flask(__name__)

JOINS = """FROM salary_record sr
JOIN salary_amount sa ON sr.amount_id = sa.id
JOIN job_title jt ON sr.job_title_id = jt.id
JOIN experience_level el ON sr.experience_code = el.code
JOIN company_size cs ON sr.size_code = cs.code"""


def connect():
    return pymysql.connect(host="localhost", user="root", password=PASSWORD,
                           database="ds_salary", cursorclass=pymysql.cursors.DictCursor)


def query(sql, args=None):
    with connect() as con, con.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


@app.errorhandler(pymysql.MySQLError)
def database_error(e):
    return jsonify(error=str(e.args[-1])), 400


@app.get("/")
def home():
    return send_file(Path(__file__).with_name("index.html"))


@app.get("/api/stats")
def stats():
    def group(column):
        return query(f"SELECT {column} AS label, COUNT(*) AS records, "
                     f"CAST(AVG(sa.salary_in_usd) AS DOUBLE) AS average {JOINS} "
                     f"GROUP BY {column} ORDER BY {column}")
    total = query(f"SELECT COUNT(*) AS records, CAST(AVG(sa.salary_in_usd) AS DOUBLE) AS average {JOINS}")[0]
    return jsonify(total=total, charts={
        "Average salary by year": group("sa.work_year"),
        "By experience level": group("el.name"),
        "By job category": group("jt.category"),
        "By company size": group("cs.name"),
        "By remote ratio": group("sr.remote_ratio")})


@app.get("/api/search")
def search():
    return jsonify(query(
        f"SELECT sr.id, jt.title, el.name AS experience, cs.name AS size, sr.remote_ratio, "
        f"CAST(sa.salary_in_usd AS DOUBLE) AS salary {JOINS} "
        "WHERE jt.title LIKE %s AND sa.work_year = %s ORDER BY sa.salary_in_usd DESC LIMIT 100",
        (f"%{request.args.get('title', '')}%", request.args.get("year", 2025))))


@app.get("/api/titles")
def titles():
    return jsonify(query("SELECT id, title FROM job_title ORDER BY title"))


@app.get("/api/audit")
def audit():
    return jsonify(query("SELECT record_id, action, changed_by, CAST(changed_at AS CHAR) AS changed_at "
                         "FROM salary_audit ORDER BY id DESC LIMIT 10"))


@app.post("/api/records")
def add():
    d = request.get_json()
    year, salary, usd = int(d["year"]), int(d["salary"]), int(d["usd"])
    with connect() as con, con.cursor() as cur:  # not committed if anything fails
        cur.execute("SELECT id, salary_in_usd FROM salary_amount "
                    "WHERE work_year=%s AND currency_code='USD' AND salary=%s", (year, salary))
        row = cur.fetchone()
        if row and row["salary_in_usd"] != usd:
            return jsonify(error="For USD, salary and salary in USD must match"), 400
        if row:
            amount_id = row["id"]
        else:
            cur.execute("INSERT INTO salary_amount (work_year, currency_code, salary, salary_in_usd) "
                        "VALUES (%s, 'USD', %s, %s)", (year, salary, usd))
            amount_id = cur.lastrowid
        cur.execute("INSERT INTO salary_record (amount_id, experience_code, employment_code, job_title_id, "
                    "residence_code, remote_ratio, location_code, size_code) "
                    "VALUES (%s, %s, %s, %s, 'US', %s, 'US', %s)",
                    (amount_id, d["experience"], d["employment"], d["title"], d["remote"], d["size"]))
        new_id = cur.lastrowid
        con.commit()
    return jsonify(message=f"Added record {new_id}")


@app.delete("/api/records/<int:record_id>")
def delete(record_id):
    if record_id <= ORIGINAL_ROWS:
        return jsonify(error="Original records cannot be deleted"), 400
    with connect() as con, con.cursor() as cur:
        if not cur.execute("DELETE FROM salary_record WHERE id=%s", (record_id,)):
            return jsonify(error="No record has that ID"), 404
        con.commit()
    return jsonify(message=f"Deleted record {record_id}")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
