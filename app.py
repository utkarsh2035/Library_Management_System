from __future__ import annotations

import html
import json
import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "library.sqlite3"
STATIC_DIR = BASE_DIR / "static"
SESSION_COOKIE = "lms_session"
FINE_PER_DAY = 10

sessions: dict[str, dict] = {}


def today_iso() -> str:
    return date.today().isoformat()


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                name TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                code_from TEXT NOT NULL,
                code_to TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                serial_no TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                author TEXT NOT NULL,
                category_id INTEGER NOT NULL,
                item_type TEXT NOT NULL CHECK(item_type IN ('Book', 'Movie')),
                status TEXT NOT NULL DEFAULT 'Available',
                cost REAL NOT NULL DEFAULT 0,
                procurement_date TEXT NOT NULL,
                FOREIGN KEY(category_id) REFERENCES categories(id)
            );

            CREATE TABLE IF NOT EXISTS memberships (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                membership_no TEXT UNIQUE NOT NULL,
                first_name TEXT NOT NULL,
                last_name TEXT NOT NULL,
                contact_number TEXT NOT NULL,
                contact_address TEXT NOT NULL,
                aadhar_no TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Active',
                amount_pending REAL NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS issue_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                membership_id INTEGER NOT NULL,
                item_id INTEGER NOT NULL,
                requested_date TEXT NOT NULL,
                fulfilled_date TEXT,
                status TEXT NOT NULL DEFAULT 'Pending',
                FOREIGN KEY(membership_id) REFERENCES memberships(id),
                FOREIGN KEY(item_id) REFERENCES items(id)
            );

            CREATE TABLE IF NOT EXISTS issues (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                membership_id INTEGER NOT NULL,
                issue_date TEXT NOT NULL,
                return_date TEXT NOT NULL,
                actual_return_date TEXT,
                fine_calculated REAL NOT NULL DEFAULT 0,
                fine_paid INTEGER NOT NULL DEFAULT 0,
                issue_remarks TEXT,
                return_remarks TEXT,
                status TEXT NOT NULL DEFAULT 'Active',
                FOREIGN KEY(item_id) REFERENCES items(id),
                FOREIGN KEY(membership_id) REFERENCES memberships(id)
            );
            """
        )

        if not conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            conn.executemany(
                "INSERT INTO users(username,password,name,is_admin,active) VALUES(?,?,?,?,1)",
                [
                    ("adm", "adm", "Administrator", 1),
                    ("user", "user", "Library User", 0),
                ],
            )

        if not conn.execute("SELECT 1 FROM categories LIMIT 1").fetchone():
            conn.executemany(
                "INSERT INTO categories(name,code_from,code_to) VALUES(?,?,?)",
                [
                    ("Science", "SC(B/M)000001", "SC(B/M)000004"),
                    ("Economics", "EC(B/M)000001", "EC(B/M)000004"),
                    ("Fiction", "FC(B/M)000001", "FC(B/M)000004"),
                    ("Children", "CH(B/M)000001", "CH(B/M)000004"),
                    ("Personal Development", "PD(B/M)000001", "PD(B/M)000004"),
                ],
            )

        if not conn.execute("SELECT 1 FROM memberships LIMIT 1").fetchone():
            conn.executemany(
                """
                INSERT INTO memberships(membership_no,first_name,last_name,contact_number,contact_address,aadhar_no,start_date,end_date,status,amount_pending)
                VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                [
                    ("M0001", "Asha", "Rao", "9876543210", "Hyderabad", "111122223333", today_iso(), (date.today() + timedelta(days=180)).isoformat(), "Active", 0),
                    ("M0002", "Vikram", "Singh", "9123456780", "Guntur", "444455556666", today_iso(), (date.today() + timedelta(days=365)).isoformat(), "Active", 0),
                    ("M0003", "Neha", "Kumar", "9988776655", "Vijayawada", "777788889999", today_iso(), (date.today() - timedelta(days=5)).isoformat(), "Inactive", 50),
                ],
            )

        if not conn.execute("SELECT 1 FROM items LIMIT 1").fetchone():
            cats = {row["name"]: row["id"] for row in conn.execute("SELECT * FROM categories")}
            items = [
                ("SCB000001", "Brief History of Time", "Stephen Hawking", "Science", "Book", "Available", 450, "2025-01-10"),
                ("SCB000002", "The Selfish Gene", "Richard Dawkins", "Science", "Book", "Available", 390, "2025-02-11"),
                ("ECB000001", "Basic Economics", "Thomas Sowell", "Economics", "Book", "Available", 520, "2025-03-04"),
                ("FCB000001", "The Alchemist", "Paulo Coelho", "Fiction", "Book", "Available", 250, "2025-03-20"),
                ("CHB000001", "Matilda", "Roald Dahl", "Children", "Book", "Available", 275, "2025-04-01"),
                ("PDB000001", "Atomic Habits", "James Clear", "Personal Development", "Book", "Available", 499, "2025-04-10"),
                ("SCM000001", "Cosmos", "Carl Sagan", "Science", "Movie", "Available", 350, "2025-04-15"),
                ("FCM000001", "Life Is Beautiful", "Roberto Benigni", "Fiction", "Movie", "Available", 300, "2025-04-20"),
            ]
            conn.executemany(
                """
                INSERT INTO items(serial_no,title,author,category_id,item_type,status,cost,procurement_date)
                VALUES(?,?,?,?,?,?,?,?)
                """,
                [(s, t, a, cats[c], typ, st, cost, pd) for s, t, a, c, typ, st, cost, pd in items],
            )


def query_all(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with db() as conn:
        return conn.execute(sql, params).fetchall()


def query_one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    with db() as conn:
        return conn.execute(sql, params).fetchone()


def execute(sql: str, params: tuple = ()) -> int:
    with db() as conn:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def money(value) -> str:
    return f"{float(value or 0):.2f}"


def next_membership_no() -> str:
    row = query_one("SELECT COUNT(*) AS c FROM memberships")
    return f"M{int(row['c']) + 1:04d}"


def calculate_fine(due_date: str, actual_date: str) -> int:
    due = parse_date(due_date)
    actual = parse_date(actual_date)
    if not due or not actual or actual <= due:
        return 0
    return (actual - due).days * FINE_PER_DAY


def layout(handler: BaseHTTPRequestHandler, title: str, body: str, active: str = "") -> bytes:
    user = current_user(handler)
    nav = ""
    if user:
        home = "/admin/home" if user["is_admin"] else "/user/home"
        maintenance = '<a href="/maintenance">Maintenance</a>' if user["is_admin"] else ""
        nav = f"""
        <nav class="topbar">
          <a class="brand" href="{home}">Library Management System</a>
          <div class="navlinks">
            {maintenance}
            <a href="/reports">Reports</a>
            <a href="/transactions">Transactions</a>
            <a href="/logout">Log Out</a>
          </div>
        </nav>
        """
    else:
        nav = """
        <nav class="topbar">
          <a class="brand" href="/">Library Management System</a>
          <div class="navlinks"><a href="/admin/login">Admin Login</a><a href="/user/login">User Login</a></div>
        </nav>
        """
    flash = pop_flash(handler)
    flash_html = f'<div class="flash {esc(flash["type"])}">{esc(flash["message"])}</div>' if flash else ""
    html_doc = f"""<!doctype html>
    <html lang="en">
    <head>
      <meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>{esc(title)}</title>
      <link rel="stylesheet" href="/static/style.css">
    </head>
    <body>
      {nav}
      <main class="shell">
        {flash_html}
        {body}
      </main>
    </body>
    </html>"""
    return html_doc.encode("utf-8")


def form_input(label: str, name: str, value: str = "", type_: str = "text", required: bool = True, extra: str = "") -> str:
    req = "required" if required else ""
    return f'<label>{esc(label)}<input type="{type_}" name="{esc(name)}" value="{esc(value)}" {req} {extra}></label>'


def select(name: str, options: list[tuple[str, str]], selected: str = "", label: str = "", required: bool = True) -> str:
    req = "required" if required else ""
    opts = '<option value="">Select</option>' + "".join(
        f'<option value="{esc(v)}" {"selected" if str(v) == str(selected) else ""}>{esc(t)}</option>' for v, t in options
    )
    label_start = f"<label>{esc(label)}" if label else ""
    label_end = "</label>" if label else ""
    return f'{label_start}<select name="{esc(name)}" {req}>{opts}</select>{label_end}'


def table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body or f"<tr><td colspan={len(headers)}>No records found.</td></tr>"}</tbody></table></div>'


def set_flash(handler: BaseHTTPRequestHandler, message: str, type_: str = "info") -> None:
    sid = get_session_id(handler)
    if sid:
        sessions.setdefault(sid, {})["flash"] = {"message": message, "type": type_}


def pop_flash(handler: BaseHTTPRequestHandler) -> dict | None:
    sid = get_session_id(handler)
    if sid and sid in sessions:
        return sessions[sid].pop("flash", None)
    return None


def get_session_id(handler: BaseHTTPRequestHandler) -> str | None:
    raw = handler.headers.get("Cookie", "")
    jar = cookies.SimpleCookie(raw)
    morsel = jar.get(SESSION_COOKIE)
    return morsel.value if morsel else None


def current_user(handler: BaseHTTPRequestHandler) -> dict | None:
    sid = get_session_id(handler)
    if not sid or sid not in sessions:
        return None
    return sessions[sid].get("user")


def require_login(handler: BaseHTTPRequestHandler, admin: bool = False) -> dict | None:
    user = current_user(handler)
    if not user:
        handler.redirect("/")
        return None
    if admin and not user["is_admin"]:
        set_flash(handler, "Only admin can access maintenance.", "error")
        handler.redirect("/user/home")
        return None
    return user


class App(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = urlparse(self.path).path
        routes = {
            "/": self.index,
            "/admin/login": lambda: self.login("admin"),
            "/user/login": lambda: self.login("user"),
            "/admin/home": lambda: self.home(True),
            "/user/home": lambda: self.home(False),
            "/transactions": self.transactions,
            "/book-available": self.book_available,
            "/search-results": self.search_results,
            "/issue": self.issue_book,
            "/return": self.return_book,
            "/pay-fine": self.pay_fine,
            "/reports": self.reports,
            "/reports/books": lambda: self.report_items("Book"),
            "/reports/movies": lambda: self.report_items("Movie"),
            "/reports/memberships": self.report_memberships,
            "/reports/active-issues": self.report_active_issues,
            "/reports/overdue": self.report_overdue,
            "/reports/issue-requests": self.report_issue_requests,
            "/maintenance": self.maintenance,
            "/membership/add": self.add_membership,
            "/membership/update": self.update_membership,
            "/item/add": self.add_item,
            "/item/update": self.update_item,
            "/users": self.user_management,
            "/confirmation": self.confirmation,
            "/cancel": self.cancel,
            "/logout": self.logout,
        }
        if path.startswith("/static/"):
            return self.static(path)
        handler = routes.get(path)
        if handler:
            return handler()
        self.send_error(404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        routes = {
            "/admin/login": lambda: self.login_post("admin"),
            "/user/login": lambda: self.login_post("user"),
            "/book-available": self.search_results,
            "/issue": self.issue_book_post,
            "/return": self.return_book_post,
            "/pay-fine": self.pay_fine_post,
            "/membership/add": self.add_membership_post,
            "/membership/update": self.update_membership_post,
            "/item/add": self.add_item_post,
            "/item/update": self.update_item_post,
            "/users": self.user_management_post,
        }
        handler = routes.get(path)
        if handler:
            return handler()
        self.send_error(404)

    def read_form(self) -> dict[str, str]:
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8")
        return {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}

    def send_html(self, title: str, body: str, active: str = "") -> None:
        content = layout(self, title, body, active)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def static(self, path: str) -> None:
        safe_name = Path(path.replace("/static/", "")).name
        target = STATIC_DIR / safe_name
        if not target.exists():
            self.send_error(404)
            return
        data = target.read_bytes()
        ctype = "text/css" if target.suffix == ".css" else "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def index(self) -> None:
        body = """
        <section class="hero">
          <div>
            <p class="eyebrow">Python + SQLite full-stack project</p>
            <h1>Library Management System</h1>
            <p>Use the workbook accounts to enter the system. Admin gets maintenance, reports, and transactions. User gets reports and transactions.</p>
            <div class="actions"><a class="btn primary" href="/admin/login">Admin Login</a><a class="btn" href="/user/login">User Login</a></div>
          </div>
          <div class="login-card">
            <h2>Workbook Credentials</h2>
            <p><strong>Admin:</strong> adm / adm</p>
            <p><strong>User:</strong> user / user</p>
          </div>
        </section>
        """
        self.send_html("Library Management System", body)

    def login(self, role: str) -> None:
        body = f"""
        <section class="panel narrow">
          <h1>{'Admin' if role == 'admin' else 'User'} Login</h1>
          <form method="post" class="form-grid">
            {form_input('User ID', 'username')}
            {form_input('Password', 'password', type_='password')}
            <button class="btn primary" type="submit">Login</button>
          </form>
        </section>
        """
        self.send_html("Login", body)

    def login_post(self, role: str) -> None:
        data = self.read_form()
        user = query_one(
            "SELECT * FROM users WHERE username=? AND password=? AND active=1",
            (data.get("username", ""), data.get("password", "")),
        )
        if not user or (role == "admin" and not user["is_admin"]) or (role == "user" and user["is_admin"]):
            self.send_html("Login", '<section class="panel narrow"><h1>Login</h1><div class="flash error">Invalid credentials for this login page.</div><a class="btn" href="/">Back</a></section>')
            return
        sid = secrets.token_urlsafe(24)
        sessions[sid] = {"user": dict(user)}
        self.send_response(303)
        self.send_header("Location", "/admin/home" if user["is_admin"] else "/user/home")
        self.send_header("Set-Cookie", f"{SESSION_COOKIE}={sid}; HttpOnly; Path=/; SameSite=Lax")
        self.end_headers()

    def home(self, admin_page: bool) -> None:
        user = require_login(self, admin=admin_page)
        if not user:
            return
        cats = query_all("SELECT * FROM categories ORDER BY id")
        cards = "".join(f'<article class="stat"><span>{esc(c["name"])}</span><strong>{esc(c["code_from"])}</strong><small>to {esc(c["code_to"])}</small></article>' for c in cats)
        body = f"""
        <section class="page-head"><h1>{'Admin Home Page' if admin_page else 'Home Page'}</h1><p>Product details by category from the workbook home pages.</p></section>
        <section class="quick-grid">
          {'<a class="module" href="/maintenance"><strong>Maintenance</strong><span>Add/update memberships, books, movies, and users.</span></a>' if user['is_admin'] else ''}
          <a class="module" href="/reports"><strong>Reports</strong><span>Master lists, active issues, overdue returns, and issue requests.</span></a>
          <a class="module" href="/transactions"><strong>Transactions</strong><span>Availability, issue, return, and fine payment.</span></a>
        </section>
        <section class="stats">{cards}</section>
        """
        self.send_html("Home", body)

    def transactions(self) -> None:
        if not require_login(self):
            return
        body = """
        <section class="page-head"><h1>Transactions</h1><p>Workbook transaction flow: check availability, issue book, return book, and pay fine.</p></section>
        <section class="quick-grid">
          <a class="module" href="/book-available"><strong>Is book available?</strong><span>Search by book/movie name or author.</span></a>
          <a class="module" href="/issue"><strong>Issue book?</strong><span>Issue date cannot be before today; return date max 15 days.</span></a>
          <a class="module" href="/return"><strong>Return book?</strong><span>Validate serial number and route to fine payment.</span></a>
          <a class="module" href="/pay-fine"><strong>Pay Fine?</strong><span>Complete pending fine transactions.</span></a>
        </section>
        """
        self.send_html("Transactions", body)

    def book_available(self) -> None:
        if not require_login(self):
            return
        items = query_all("SELECT DISTINCT title FROM items ORDER BY title")
        authors = query_all("SELECT DISTINCT author FROM items ORDER BY author")
        body = f"""
        <section class="panel">
          <h1>Book Availability</h1>
          <form method="post" class="form-grid two">
            {select('title', [(r['title'], r['title']) for r in items], label='Enter Book/Movie Name', required=False)}
            {select('author', [(r['author'], r['author']) for r in authors], label='Enter Author', required=False)}
            <button class="btn primary" type="submit">Search</button>
          </form>
        </section>
        """
        self.send_html("Book Availability", body)

    def search_results(self) -> None:
        if not require_login(self):
            return
        data = self.read_form() if self.command == "POST" else {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        title = data.get("title", "").strip()
        author = data.get("author", "").strip()
        if not title and not author:
            self.send_html("Book Availability", '<section class="panel"><h1>Book Availability</h1><div class="flash error">Please select a book/movie name or an author before submitting.</div><a class="btn" href="/book-available">Back</a></section>')
            return
        clauses, params = [], []
        if title:
            clauses.append("i.title LIKE ?")
            params.append(f"%{title}%")
        if author:
            clauses.append("i.author LIKE ?")
            params.append(f"%{author}%")
        rows = query_all(
            f"""SELECT i.*, c.name AS category FROM items i JOIN categories c ON c.id=i.category_id
            WHERE {' AND '.join(clauses)} ORDER BY i.title, i.serial_no""",
            tuple(params),
        )
        body_rows = []
        for r in rows:
            action = f'<a class="mini" href="/issue?item_id={r["id"]}">Select to issue</a>' if r["status"] == "Available" else '<span class="badge muted">Not available</span>'
            body_rows.append([esc(r["title"]), esc(r["author"]), esc(r["serial_no"]), esc(r["status"]), action])
        body = f'<section class="panel"><h1>Search Results</h1>{table(["Book/Movie Name","Author Name","Serial Number","Available","Select"], body_rows)}<a class="btn" href="/book-available">New Search</a></section>'
        self.send_html("Search Results", body)

    def issue_book(self) -> None:
        if not require_login(self):
            return
        item_id = parse_qs(urlparse(self.path).query).get("item_id", [""])[0]
        available = query_all("SELECT * FROM items WHERE status='Available' ORDER BY title")
        memberships = query_all("SELECT * FROM memberships WHERE status='Active' ORDER BY membership_no")
        selected_item = query_one("SELECT * FROM items WHERE id=?", (item_id,)) if item_id else None
        item_opts = [(str(r["id"]), f'{r["title"]} - {r["serial_no"]}') for r in available]
        member_opts = [(str(r["id"]), f'{r["membership_no"]} - {r["first_name"]} {r["last_name"]}') for r in memberships]
        return_default = (date.today() + timedelta(days=15)).isoformat()
        author_value = selected_item["author"] if selected_item else ""
        author_map = json.dumps({str(r["id"]): r["author"] for r in available})
        item_select = select('item_id', item_opts, item_id, 'Enter Book/Movie Name').replace('<select name="item_id"', '<select name="item_id" id="item_id"')
        body = f"""
        <section class="panel">
          <h1>Book Issue</h1>
          <form method="post" class="form-grid two">
            {item_select}
            {select('membership_id', member_opts, label='Membership Number')}
            {form_input('Author Name', 'author', author_value, required=False, extra='readonly id="author"')}
            {form_input('Issue Date', 'issue_date', today_iso(), 'date', extra=f'min="{today_iso()}"')}
            {form_input('Return Date', 'return_date', return_default, 'date', extra=f'max="{return_default}"')}
            <label>Remarks<textarea name="remarks"></textarea></label>
            <button class="btn primary" type="submit">Confirm Issue</button>
          </form>
          <script>
            const authors = {author_map};
            const item = document.getElementById('item_id');
            const author = document.getElementById('author');
            if (item && author) item.addEventListener('change', () => author.value = authors[item.value] || '');
          </script>
        </section>
        """
        self.send_html("Book Issue", body)

    def issue_book_post(self) -> None:
        if not require_login(self):
            return
        data = self.read_form()
        item = query_one("SELECT * FROM items WHERE id=? AND status='Available'", (data.get("item_id"),))
        member = query_one("SELECT * FROM memberships WHERE id=? AND status='Active'", (data.get("membership_id"),))
        issue_date = parse_date(data.get("issue_date"))
        return_date = parse_date(data.get("return_date"))
        max_return = date.today() + timedelta(days=15)
        if not item or not member or not issue_date or not return_date:
            return self.form_error("/issue", "Book/movie, active membership, issue date, and return date are required.")
        if issue_date < date.today():
            return self.form_error("/issue", "Issue date cannot be earlier than today.")
        if return_date > max_return:
            return self.form_error("/issue", "Return date cannot be greater than 15 days from today.")
        with db() as conn:
            issue_id = conn.execute(
                "INSERT INTO issues(item_id,membership_id,issue_date,return_date,issue_remarks) VALUES(?,?,?,?,?)",
                (item["id"], member["id"], issue_date.isoformat(), return_date.isoformat(), data.get("remarks", "")),
            ).lastrowid
            conn.execute("UPDATE items SET status='Issued' WHERE id=?", (item["id"],))
            conn.execute(
                "INSERT INTO issue_requests(membership_id,item_id,requested_date,fulfilled_date,status) VALUES(?,?,?,?,?)",
                (member["id"], item["id"], today_iso(), today_iso(), "Fulfilled"),
            )
            conn.commit()
        set_flash(self, f"Issue completed. Transaction #{issue_id}", "success")
        self.redirect("/confirmation")

    def return_book(self) -> None:
        if not require_login(self):
            return
        active = query_all(
            """SELECT iss.*, i.title, i.author, i.serial_no, m.membership_no
            FROM issues iss JOIN items i ON i.id=iss.item_id JOIN memberships m ON m.id=iss.membership_id
            WHERE iss.status='Active' ORDER BY i.title"""
        )
        opts = [(str(r["id"]), f'{r["title"]} - {r["serial_no"]} ({r["membership_no"]})') for r in active]
        body = f"""
        <section class="panel">
          <h1>Return Book</h1>
          <form method="post" class="form-grid two">
            {select('issue_id', opts, label='Name of Book/Movie and Serial No')}
            {form_input('Actual Return Date', 'actual_return_date', today_iso(), 'date')}
            <label>Remarks<textarea name="remarks"></textarea></label>
            <button class="btn primary" type="submit">Continue to Fine</button>
          </form>
        </section>
        """
        self.send_html("Return Book", body)

    def return_book_post(self) -> None:
        if not require_login(self):
            return
        data = self.read_form()
        issue = query_one("SELECT * FROM issues WHERE id=? AND status='Active'", (data.get("issue_id"),))
        actual = parse_date(data.get("actual_return_date"))
        if not issue or not actual:
            return self.form_error("/return", "A valid issued book/movie and actual return date are required.")
        fine = calculate_fine(issue["return_date"], actual.isoformat())
        execute("UPDATE issues SET actual_return_date=?, fine_calculated=?, return_remarks=? WHERE id=?", (actual.isoformat(), fine, data.get("remarks", ""), issue["id"]))
        self.redirect(f"/pay-fine?issue_id={issue['id']}")

    def pay_fine(self) -> None:
        if not require_login(self):
            return
        issue_id = parse_qs(urlparse(self.path).query).get("issue_id", [""])[0]
        issues = query_all(
            """SELECT iss.*, i.title, i.author, i.serial_no FROM issues iss JOIN items i ON i.id=iss.item_id
            WHERE iss.status='Active' AND iss.actual_return_date IS NOT NULL ORDER BY iss.id DESC"""
        )
        selected = query_one(
            """SELECT iss.*, i.title, i.author, i.serial_no FROM issues iss JOIN items i ON i.id=iss.item_id
            WHERE iss.id=?""",
            (issue_id,),
        ) if issue_id else None
        opts = [(str(r["id"]), f'{r["title"]} - {r["serial_no"]}') for r in issues]
        issue_select = select('issue_id', opts, issue_id, 'Book/Movie').replace(
            '<select name="issue_id"',
            '<select name="issue_id" onchange="if(this.value) location.href=\'/pay-fine?issue_id=\'+this.value"',
        )
        body = f"""
        <section class="panel">
          <h1>Pay Fine</h1>
          <form method="post" class="form-grid two">
            {issue_select}
            {form_input('Author Name', 'author', selected['author'] if selected else '', required=False, extra='readonly')}
            {form_input('Serial No', 'serial_no', selected['serial_no'] if selected else '', required=False, extra='readonly')}
            {form_input('Issue Date', 'issue_date', selected['issue_date'] if selected else '', 'date', required=False, extra='readonly')}
            {form_input('Return Date', 'return_date', selected['return_date'] if selected else '', 'date', required=False, extra='readonly')}
            {form_input('Actual Return Date', 'actual_return_date', selected['actual_return_date'] if selected else '', 'date', required=False, extra='readonly')}
            {form_input('Fine Calculated', 'fine_calculated', money(selected['fine_calculated']) if selected else '0.00', required=False, extra='readonly')}
            <label class="check"><input type="checkbox" name="fine_paid" value="1"> Fine Paid</label>
            <label>Remarks<textarea name="remarks">{esc(selected['return_remarks'] if selected else '')}</textarea></label>
            <button class="btn primary" type="submit">Confirm Return</button>
          </form>
        </section>
        """
        self.send_html("Pay Fine", body)

    def pay_fine_post(self) -> None:
        if not require_login(self):
            return
        data = self.read_form()
        issue = query_one("SELECT * FROM issues WHERE id=? AND status='Active'", (data.get("issue_id"),))
        if not issue:
            return self.form_error("/pay-fine", "A pending return transaction is required.")
        fine = float(issue["fine_calculated"] or 0)
        paid = data.get("fine_paid") == "1"
        if fine > 0 and not paid:
            return self.form_error(f"/pay-fine?issue_id={issue['id']}", "Pending fine must be marked as paid before completing the return.")
        with db() as conn:
            conn.execute("UPDATE issues SET fine_paid=?, return_remarks=?, status='Returned' WHERE id=?", (1 if paid or fine == 0 else 0, data.get("remarks", ""), issue["id"]))
            conn.execute("UPDATE items SET status='Available' WHERE id=?", (issue["item_id"],))
            conn.commit()
        set_flash(self, "Return transaction completed successfully.", "success")
        self.redirect("/confirmation")

    def reports(self) -> None:
        if not require_login(self):
            return
        body = """
        <section class="page-head"><h1>Available Reports</h1></section>
        <section class="quick-grid">
          <a class="module" href="/reports/books"><strong>Master List of Books</strong><span>Serial, name, author, category, status, cost.</span></a>
          <a class="module" href="/reports/movies"><strong>Master List of Movies</strong><span>Same report for movie inventory.</span></a>
          <a class="module" href="/reports/memberships"><strong>Master List of Memberships</strong><span>Active and inactive member details.</span></a>
          <a class="module" href="/reports/active-issues"><strong>Active Issues</strong><span>Current borrowed books and movies.</span></a>
          <a class="module" href="/reports/overdue"><strong>Overdue Returns</strong><span>Fine calculation at ₹10/day.</span></a>
          <a class="module" href="/reports/issue-requests"><strong>Pending Issue Requests</strong><span>Request and fulfillment dates.</span></a>
        </section>
        """
        self.send_html("Reports", body)

    def report_items(self, item_type: str) -> None:
        if not require_login(self):
            return
        rows = query_all(
            """SELECT i.*, c.name AS category FROM items i JOIN categories c ON c.id=i.category_id WHERE item_type=? ORDER BY serial_no""",
            (item_type,),
        )
        body_rows = [[esc(r["serial_no"]), esc(r["title"]), esc(r["author"]), esc(r["category"]), esc(r["status"]), money(r["cost"]), esc(r["procurement_date"])] for r in rows]
        title = f"Master List of {item_type}s"
        self.send_html(title, f'<section class="panel"><h1>{title}</h1>{table(["Serial No","Name","Author Name","Category","Status","Cost","Procurement Date"], body_rows)}</section>')

    def report_memberships(self) -> None:
        if not require_login(self):
            return
        rows = query_all("SELECT * FROM memberships ORDER BY membership_no")
        body_rows = [[esc(r["membership_no"]), esc(r["first_name"] + " " + r["last_name"]), esc(r["contact_number"]), esc(r["contact_address"]), esc(r["aadhar_no"]), esc(r["start_date"]), esc(r["end_date"]), esc(r["status"]), money(r["amount_pending"])] for r in rows]
        self.send_html("Memberships", f'<section class="panel"><h1>List of Memberships</h1>{table(["Membership Id","Name of Member","Contact Number","Contact Address","Aadhar Card No","Start Date","End Date","Status","Amount Pending"], body_rows)}</section>')

    def report_active_issues(self) -> None:
        if not require_login(self):
            return
        rows = query_all(
            """SELECT iss.*, i.serial_no, i.title, m.membership_no FROM issues iss JOIN items i ON i.id=iss.item_id JOIN memberships m ON m.id=iss.membership_id WHERE iss.status='Active' ORDER BY iss.return_date"""
        )
        body_rows = [[esc(r["serial_no"]), esc(r["title"]), esc(r["membership_no"]), esc(r["issue_date"]), esc(r["return_date"])] for r in rows]
        self.send_html("Active Issues", f'<section class="panel"><h1>Active Issues</h1>{table(["Serial No Book/Movie","Name of Book/Movie","Membership Id","Date of Issue","Date of Return"], body_rows)}</section>')

    def report_overdue(self) -> None:
        if not require_login(self):
            return
        rows = query_all(
            """SELECT iss.*, i.serial_no, i.title, m.membership_no FROM issues iss JOIN items i ON i.id=iss.item_id JOIN memberships m ON m.id=iss.membership_id WHERE iss.status='Active' AND date(iss.return_date) < date('now') ORDER BY iss.return_date"""
        )
        body_rows = []
        for r in rows:
            fine = calculate_fine(r["return_date"], today_iso())
            body_rows.append([esc(r["serial_no"]), esc(r["title"]), esc(r["membership_no"]), esc(r["issue_date"]), esc(r["return_date"]), money(fine)])
        self.send_html("Overdue Returns", f'<section class="panel"><h1>Overdue Returns</h1>{table(["Serial No Book","Name of Book","Membership Id","Date of Issue","Date of Return","Fine Calculations"], body_rows)}</section>')

    def report_issue_requests(self) -> None:
        if not require_login(self):
            return
        rows = query_all(
            """SELECT req.*, i.title, m.membership_no FROM issue_requests req JOIN items i ON i.id=req.item_id JOIN memberships m ON m.id=req.membership_id ORDER BY req.requested_date DESC"""
        )
        body_rows = [[esc(r["membership_no"]), esc(r["title"]), esc(r["requested_date"]), esc(r["fulfilled_date"] or ""), esc(r["status"])] for r in rows]
        self.send_html("Issue Requests", f'<section class="panel"><h1>Issue Requests</h1>{table(["Membership Id","Name of Book/Movie","Requested Date","Request Fulfilled Date","Status"], body_rows)}</section>')

    def maintenance(self) -> None:
        if not require_login(self, admin=True):
            return
        body = """
        <section class="page-head"><h1>Housekeeping</h1><p>Admin-only maintenance module required by the workbook.</p></section>
        <section class="quick-grid">
          <a class="module" href="/membership/add"><strong>Add Membership</strong><span>All fields mandatory, default six months.</span></a>
          <a class="module" href="/membership/update"><strong>Update Membership</strong><span>Extend or cancel a membership.</span></a>
          <a class="module" href="/item/add"><strong>Add Book/Movie</strong><span>Add one or more inventory copies.</span></a>
          <a class="module" href="/item/update"><strong>Update Book/Movie</strong><span>Change status/date by serial number.</span></a>
          <a class="module" href="/users"><strong>User Management</strong><span>Create or update active/admin users.</span></a>
        </section>
        """
        self.send_html("Maintenance", body)

    def add_membership(self) -> None:
        if not require_login(self, admin=True):
            return
        body = f"""
        <section class="panel"><h1>Add Membership</h1>
          <form method="post" class="form-grid two">
            {form_input('First Name', 'first_name')}{form_input('Last Name', 'last_name')}
            {form_input('Contact Number', 'contact_number')}{form_input('Contact Address', 'contact_address')}
            {form_input('Aadhar Card No', 'aadhar_no')}{form_input('Start Date', 'start_date', today_iso(), 'date')}
            <fieldset><legend>Membership</legend>
              <label class="check"><input type="radio" name="duration" value="180" checked> Six months</label>
              <label class="check"><input type="radio" name="duration" value="365"> One year</label>
              <label class="check"><input type="radio" name="duration" value="730"> Two years</label>
            </fieldset>
            <button class="btn primary" type="submit">Add Membership</button>
          </form>
        </section>"""
        self.send_html("Add Membership", body)

    def add_membership_post(self) -> None:
        if not require_login(self, admin=True):
            return
        d = self.read_form()
        required = ["first_name", "last_name", "contact_number", "contact_address", "aadhar_no", "start_date"]
        if any(not d.get(k, "").strip() for k in required):
            return self.form_error("/membership/add", "All fields are required.")
        start = parse_date(d.get("start_date"))
        if not start:
            return self.form_error("/membership/add", "Valid start date is required.")
        duration = int(d.get("duration", "180"))
        end = start + timedelta(days=duration)
        execute(
            """INSERT INTO memberships(membership_no,first_name,last_name,contact_number,contact_address,aadhar_no,start_date,end_date,status)
            VALUES(?,?,?,?,?,?,?,?, 'Active')""",
            (next_membership_no(), d["first_name"], d["last_name"], d["contact_number"], d["contact_address"], d["aadhar_no"], start.isoformat(), end.isoformat()),
        )
        set_flash(self, "Membership added successfully.", "success")
        self.redirect("/confirmation")

    def update_membership(self) -> None:
        if not require_login(self, admin=True):
            return
        members = query_all("SELECT * FROM memberships ORDER BY membership_no")
        body = f"""
        <section class="panel"><h1>Update Membership</h1>
          <form method="post" class="form-grid two">
            {select('membership_id', [(str(m['id']), f'{m["membership_no"]} - {m["first_name"]} {m["last_name"]}') for m in members], label='Membership Number')}
            <fieldset><legend>Membership Extension</legend>
              <label class="check"><input type="radio" name="duration" value="180" checked> Six months</label>
              <label class="check"><input type="radio" name="duration" value="365"> One year</label>
              <label class="check"><input type="radio" name="duration" value="730"> Two years</label>
              <label class="check"><input type="radio" name="duration" value="remove"> Membership Remove</label>
            </fieldset>
            <button class="btn primary" type="submit">Update Membership</button>
          </form>
        </section>"""
        self.send_html("Update Membership", body)

    def update_membership_post(self) -> None:
        if not require_login(self, admin=True):
            return
        d = self.read_form()
        m = query_one("SELECT * FROM memberships WHERE id=?", (d.get("membership_id"),))
        if not m:
            return self.form_error("/membership/update", "Membership number is mandatory.")
        if d.get("duration") == "remove":
            with db() as conn:
                active_issues = conn.execute(
                    "SELECT item_id FROM issues WHERE membership_id=? AND status='Active'",
                    (m["id"],),
                ).fetchall()
                for issue in active_issues:
                    conn.execute("UPDATE items SET status='Available' WHERE id=?", (issue["item_id"],))
                conn.execute("DELETE FROM issue_requests WHERE membership_id=?", (m["id"],))
                conn.execute("DELETE FROM issues WHERE membership_id=?", (m["id"],))
                conn.execute("DELETE FROM memberships WHERE id=?", (m["id"],))
                conn.commit()
            set_flash(self, "Membership removed successfully.", "success")
        else:
            base = max(parse_date(m["end_date"]) or date.today(), date.today())
            end = base + timedelta(days=int(d.get("duration", "180")))
            execute("UPDATE memberships SET end_date=?, status='Active' WHERE id=?", (end.isoformat(), m["id"]))
            set_flash(self, "Membership extended.", "success")
        self.redirect("/confirmation")

    def add_item(self) -> None:
        if not require_login(self, admin=True):
            return
        cats = query_all("SELECT * FROM categories ORDER BY name")
        body = f"""
        <section class="panel"><h1>Add Book/Movie</h1>
          <form method="post" class="form-grid two">
            <fieldset><legend>Type</legend><label class="check"><input type="radio" name="item_type" value="Book" checked> Book</label><label class="check"><input type="radio" name="item_type" value="Movie"> Movie</label></fieldset>
            {form_input('Book/Movie Name', 'title')}{form_input('Author Name', 'author')}
            {select('category_id', [(str(c['id']), c['name']) for c in cats], label='Category')}
            {form_input('Date of Procurement', 'procurement_date', today_iso(), 'date')}
            {form_input('Cost', 'cost', '0', 'number', extra='step="0.01" min="0"')}
            {form_input('Quantity/Copies', 'quantity', '1', 'number', extra='min="1"')}
            <button class="btn primary" type="submit">Add Book/Movie</button>
          </form>
        </section>"""
        self.send_html("Add Item", body)

    def add_item_post(self) -> None:
        if not require_login(self, admin=True):
            return
        d = self.read_form()
        required = ["title", "author", "category_id", "procurement_date", "quantity"]
        if any(not d.get(k, "").strip() for k in required):
            return self.form_error("/item/add", "All fields are required.")
        qty = max(1, int(d.get("quantity", "1")))
        with db() as conn:
            current_count = conn.execute("SELECT COUNT(*) AS c FROM items").fetchone()["c"]
            for n in range(qty):
                serial = f"{'B' if d.get('item_type') == 'Book' else 'M'}{current_count + n + 1:06d}"
                conn.execute(
                    "INSERT INTO items(serial_no,title,author,category_id,item_type,status,cost,procurement_date) VALUES(?,?,?,?,?,'Available',?,?)",
                    (serial, d["title"], d["author"], d["category_id"], d.get("item_type", "Book"), float(d.get("cost") or 0), d["procurement_date"]),
                )
            conn.commit()
        set_flash(self, f"{qty} item copy/copies added.", "success")
        self.redirect("/confirmation")

    def update_item(self) -> None:
        if not require_login(self, admin=True):
            return
        items = query_all("SELECT * FROM items ORDER BY title, serial_no")
        body = f"""
        <section class="panel"><h1>Update Book/Movie</h1>
          <form method="post" class="form-grid two">
            {select('item_id', [(str(i['id']), f'{i["title"]} - {i["serial_no"]}') for i in items], label='Book/Movie Name and Serial No')}
            {select('status', [('Available','Available'),('Issued','Issued'),('Lost','Lost'),('Damaged','Damaged')], label='Status')}
            {form_input('Date', 'procurement_date', today_iso(), 'date')}
            <button class="btn primary" type="submit">Update Book/Movie</button>
          </form>
        </section>"""
        self.send_html("Update Item", body)

    def update_item_post(self) -> None:
        if not require_login(self, admin=True):
            return
        d = self.read_form()
        if not d.get("item_id") or not d.get("status") or not d.get("procurement_date"):
            return self.form_error("/item/update", "All fields are required.")
        execute("UPDATE items SET status=?, procurement_date=? WHERE id=?", (d["status"], d["procurement_date"], d["item_id"]))
        set_flash(self, "Book/movie updated.", "success")
        self.redirect("/confirmation")

    def user_management(self) -> None:
        if not require_login(self, admin=True):
            return
        users = query_all("SELECT * FROM users ORDER BY username")
        body = f"""
        <section class="panel"><h1>User Management</h1>
          <form method="post" class="form-grid two">
            <fieldset><legend>User Type</legend><label class="check"><input type="radio" name="mode" value="new" checked> New User</label><label class="check"><input type="radio" name="mode" value="existing"> Existing User</label></fieldset>
            {select('existing_id', [(str(u['id']), u['username']) for u in users], label='Existing User', required=False)}
            {form_input('Name', 'name')}{form_input('User ID', 'username')}
            {form_input('Password', 'password', type_='password')}
            <label class="check"><input type="checkbox" name="active" value="1" checked> Active</label>
            <label class="check"><input type="checkbox" name="is_admin" value="1"> Admin</label>
            <button class="btn primary" type="submit">Save User</button>
          </form>
          {table(['User ID','Name','Active','Admin'], [[esc(u['username']), esc(u['name']), 'Yes' if u['active'] else 'No', 'Yes' if u['is_admin'] else 'No'] for u in users])}
        </section>"""
        self.send_html("User Management", body)

    def user_management_post(self) -> None:
        if not require_login(self, admin=True):
            return
        d = self.read_form()
        active = 1 if d.get("active") == "1" else 0
        is_admin = 1 if d.get("is_admin") == "1" else 0
        if d.get("mode") == "existing":
            if not d.get("existing_id") or not d.get("name"):
                return self.form_error("/users", "Existing user and name are mandatory.")
            if d.get("password"):
                execute("UPDATE users SET name=?, password=?, active=?, is_admin=? WHERE id=?", (d["name"], d["password"], active, is_admin, d["existing_id"]))
            else:
                execute("UPDATE users SET name=?, active=?, is_admin=? WHERE id=?", (d["name"], active, is_admin, d["existing_id"]))
            set_flash(self, "User updated.", "success")
        else:
            if not d.get("name") or not d.get("username") or not d.get("password"):
                return self.form_error("/users", "Name, user ID, and password are mandatory.")
            try:
                execute("INSERT INTO users(username,password,name,is_admin,active) VALUES(?,?,?,?,?)", (d["username"], d["password"], d["name"], is_admin, active))
            except sqlite3.IntegrityError:
                return self.form_error("/users", "User ID already exists.")
            set_flash(self, "User created.", "success")
        self.redirect("/confirmation")

    def form_error(self, back: str, message: str) -> None:
        self.send_html("Validation Error", f'<section class="panel narrow"><h1>Validation Error</h1><div class="flash error">{esc(message)}</div><a class="btn" href="{esc(back)}">Back</a><a class="btn muted" href="/cancel">Cancel</a></section>')

    def confirmation(self) -> None:
        if not require_login(self):
            return
        self.send_html("Confirmation", '<section class="panel narrow success-panel"><h1>Transaction completed successfully.</h1><a class="btn primary" href="/transactions">Transactions</a><a class="btn" href="/reports">Reports</a></section>')

    def cancel(self) -> None:
        if not require_login(self):
            return
        self.send_html("Cancel", '<section class="panel narrow"><h1>Transaction cancelled</h1><a class="btn" href="/transactions">Transactions</a></section>')

    def logout(self) -> None:
        sid = get_session_id(self)
        if sid:
            sessions.pop(sid, None)
        self.send_response(303)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", f"{SESSION_COOKIE}=; Max-Age=0; Path=/")
        self.end_headers()

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} - {fmt % args}")


def main() -> None:
    init_db()
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("127.0.0.1", port), App)
    try:
        print(f"Library Management System running at http://127.0.0.1:{port}", flush=True)
    except OSError:
        pass
    server.serve_forever()


if __name__ == "__main__":
    main()
