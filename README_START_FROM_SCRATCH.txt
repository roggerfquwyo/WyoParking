PARKING DJANGO APP - WINDOWS POWERSHELL SETUP FROM SCRATCH

1. Extract this ZIP to a new folder, for example:
   C:\Users\YourUser\Downloads\parking_django_app_fixed

2. Open PowerShell in the folder that contains manage.py. In this archive,
   manage.py is inside the parking_project folder.

3. Create and activate a virtual environment:
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   If Python 3.12 is not installed, run `py --list` and use an installed
   Python version compatible with requirements.txt.

4. Install dependencies:
   python -m pip install --upgrade pip
   pip install -r requirements.txt

5. Apply the included migrations (the core initial migration is included):
   python manage.py migrate

6. Create the site superuser:
   python manage.py createsuperuser

7. Start the development server:
   python manage.py runserver

8. Visit:
   Registration: http://127.0.0.1:8000/register/
   Organization login: http://127.0.0.1:8000/login/
   Super-admin dashboard: http://127.0.0.1:8000/super-admin/
   Public explore: http://127.0.0.1:8000/explore/
   Django admin: http://127.0.0.1:8000/django-admin/

Registration includes password and confirmation. An organization chooses its
password at registration; its account remains inactive until a superuser
approves it. Approval activates the account and preserves the chosen password.

For a truly fresh install, do not copy an old db.sqlite3 into this project.
If you already have important data in an old database, back it up and do not
replace/delete it without a migration plan.
