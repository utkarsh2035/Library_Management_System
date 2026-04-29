# Library Management System

A full-stack Python library management website built from the provided Excel workbook requirements.

## Features

- Admin and user login
- Role-based access
- Admin maintenance module
- Add, update, and remove memberships
- Add and update books/movies
- User management
- Book/movie availability search
- Issue and return transactions
- Fine payment validation
- Reports for books, movies, memberships, active issues, overdue returns, and issue requests

## Login

- Admin: `adm` / `adm`
- User: `user` / `user`

## Run Locally

```powershell
python app.py
```

Then open:

```text
http://127.0.0.1:8000
```

The app uses SQLite and creates `library.sqlite3` automatically with seed data.
