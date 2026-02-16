# Psychologist Website

## Project Overview

The **Psychologist Website** is a clinic web application developed for a professional psychologist as a real client project. The platform provides information about the psychologist, allows patients to explore media content such as podcasts and magazines, and enables users to register and book appointments online.

This system was designed to improve accessibility to psychological services and simplify appointment scheduling for patients.

---

## Features

### Public Pages

* Home page introducing the psychologist
* About page with professional background information
* Media section including:

  * Podcasts
  * Videos
  * Magazine publications
* Responsive and user-friendly interface

### Authentication

* Patient registration
* Patient login
* Doctor login

### Patient Dashboard

* Book appointments
* View appointment information

### Doctor Dashboard

* View scheduled appointments
* Manage patient interactions

---

## Project Structure

```
PSYCHOLOGIST_WEBSITE/
│
├── static/
│   ├── css/
│   ├── images/
│   └── js/
│
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── about.html
│   ├── appointment.html
│   ├── media.html
│   ├── doctor_login.html
│   ├── doctor_dashboard.html
│   ├── doctor_media.html
│   ├── patient_login.html
│   └── patient_dashboard.html
│
├── app.py
├── reset.py
├── requirements.txt
├── therapy.db
└── Procfile
```

---

## Technologies Used

* Python
* Flask
* HTML5
* CSS3
* JavaScript
* SQLite
* Jinja2 Templates

---

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/your-username/psychologist-website.git
cd psychologist-website
```

### 2. Create virtual environment

```bash
python -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Run the application

```bash
python app.py
```

---

## Database

The application uses a SQLite database:

```
therapy.db
```

It stores:

* Users
* Appointments
* Login credentials

---

## Real Client Project

This project was developed and delivered for a **clinic psychologist** as a paid freelance project. The goal was to create a simple and professional website where patients could:

* Learn about the psychologist
* Access educational media content
* Schedule appointments online

---

## Author

Farangiz Bekmurodova

---

## License

This project is intended for portfolio and demonstration purposes.
