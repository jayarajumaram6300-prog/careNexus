# careNexus — Care Connect AI Intelligence Patient Trigger Alert Notification Platform

**careNexus** is a full-stack clinical monitoring, AI patient risk triage, trigger alerting, and notification coordination platform built with **Python/Flask**, **Boto3**, **Amazon DynamoDB**, **Amazon SNS**, **AWS IAM Roles (EC2 Instance Profiles)**, and a responsive **HTML5 / CSS3 / JavaScript** frontend.

> **Live Demo:** [https://carenexus-nu.vercel.app](https://carenexus-nu.vercel.app)

---

## Screenshots

### Command Center Dashboard
![Command Center Dashboard](docs/screenshots/dashboard.png)

### Patients Roster & AI Risk Scores
![Patients Roster](docs/screenshots/patients.png)

### Vitals Intake & AI Triage Simulator
![Vitals Intake and AI Triage](docs/screenshots/vitals.png)

### Trigger Alerts Center
![Trigger Alerts Center](docs/screenshots/alerts.png)

### AI Trigger Rules & Thresholds
![AI Trigger Rules](docs/screenshots/rules.png)

### Amazon SNS Notification Hub & Diagnostics
![Amazon SNS Notification Hub](docs/screenshots/notifications.png)

---

## 1. Project Overview & Problem Statement

- **Project Name:** `careNexus`
- **Problem Statement:** Care connect AI intelligence patient trigger alert notification platform.
- **Solution:** Care teams monitor connected patients whose vital readings arrive from bedside monitors, IoT wearables, or manual check-ins. Every reading passes through careNexus's **NEWS2-inspired AI Risk & Trigger Evaluation Engine**, which:
  1. Computes a real-time clinical deterioration risk score (`0–100`) and triage level (`normal`, `elevated`, `high`, `critical`).
  2. Evaluates global and patient-specific clinical trigger rules (`SpO2 < 90%`, `HR > 130 bpm`, `Systolic BP ≥ 180 mmHg`, `Temp ≥ 38.5°C`, `Blood Glucose < 70 mg/dL`, `RR > 24/min`, etc.).
  3. Automatically creates structured **Patient Trigger Alerts** with AI clinical guidance.
  4. Dispatches notifications through **Amazon SNS** (or logs realistic **Simulated SNS** dispatches in Local Demo Mode).
  5. Tracks alert lifecycle workflows (`open` → `acknowledged` → `escalated` → `resolved`) with audit notes.

---

## 2. Key Features

- **Command Center Dashboard (`/`):** KPI metrics, priority alert queue with one-click Acknowledge/Escalate/Resolve, risk & severity distribution charts, high-risk patient roster, and live SNS notification feed.
- **Patients Roster (`/patients`):** Full CRUD enrollment, search & status filtering, AI risk breakdown modal, and direct link to log vitals.
- **Vitals Intake & AI Triage (`/vitals`):** Submit manual/bedside/wearable vital readings with real-time AI analysis, plus one-click **Scenario Simulator** (Hypoxemia, Hypertensive Surge, Hypoglycemia, Sepsis, Normal) to test end-to-end trigger → alert → SNS notification.
- **Trigger Alerts Center (`/alerts`):** Full lifecycle management (`open`, `acknowledged`, `escalated`, `resolved`), manual alert creation, resolution notes modal, filtering, and deletion.
- **AI Trigger Rules (`/rules`):** Full CRUD rule builder supporting global (`ALL`) or patient-specific rules, active/paused toggle, severity, notification channel, and AI clinical guidance.
- **Amazon SNS Notification Hub (`/notifications`):** AWS vs Local Demo diagnostics panel, test SNS notification sender, complete dispatch log, and local demo reset button.
- **Zero-Credential-Leak Security:** Uses Boto3's default credential provider chain (IAM Instance Profile on EC2). Never hardcodes AWS access keys or secret keys.

---

## 3. Technology Stack

- **Backend:** Python 3, Flask (single-file `app.py`)
- **AWS SDK:** Boto3 / Botocore
- **Frontend:** HTML5, CSS3, Vanilla JavaScript (zero external CDN dependencies)
- **Database:** Amazon DynamoDB (AWS Mode) / Persistent JSON in `instance/demo_data.json` (Local Demo Mode)
- **Notifications:** Amazon SNS (AWS Mode) / Local Simulated SNS Log (Local Demo Mode)
- **Hosting:** Amazon EC2 (with Gunicorn + IAM Instance Profile)
- **Access Management:** AWS IAM Role + Instance Profile (least privilege)

---

## 4. Folder Structure

```text
project/
├── app.py                     # Complete Flask backend, AI engine, DynamoDB & SNS integration
├── requirements.txt           # Python dependencies
├── .env.example               # Non-secret environment configuration template
├── .gitignore                 # Git exclusions
├── iam-policy.json            # Least-privilege IAM policy for EC2 Instance Profile
├── README.md                  # Full documentation & AWS deployment guide
│
├── templates/
│   ├── base.html              # Shared responsive layout, sidebar, modals, toasts
│   ├── index.html             # Command Center Dashboard
│   ├── patients.html          # Patients Roster & Profiles
│   ├── vitals.html            # Vitals Intake, AI Triage & Simulator
│   ├── alerts.html            # Trigger Alerts Lifecycle Center
│   ├── rules.html             # AI Trigger Rules & Thresholds
│   └── notifications.html     # SNS Notification Hub & Diagnostics
│
├── static/
│   ├── css/
│   │   └── style.css          # Clinical command center design system
│   ├── js/
│   │   └── script.js          # Full REST API client & interactive UI logic
│   └── images/
│       └── carenexus-logo.svg # Custom brand icon
│
└── instance/
    └── demo_data.json         # Persistent local demo storage (auto-created on boot)
```

---

## 5. Application Architecture

```text
Wearables / Bedside / Care Team Browser
                  │
                  ▼
     Flask Application (app.py on EC2)
       ├── REST APIs & HTML Templates
       ├── AI Risk & Trigger Evaluation Engine
       └── Boto3 (IAM Instance Profile — No Hardcoded Keys)
             │                    │
             ▼                    ▼
     Amazon DynamoDB         Amazon SNS
   (5 Persistent Tables)   (Topic: careNexus-patient-alerts)
                                  │
                                  ▼
                      Email / SMS / Pager Subscribers
```

---

## 6. Amazon DynamoDB Table Design

| Table Name (Default) | Env Variable | Partition Key | Sort Key | Purpose |
|---|---|---|---|---|
| `careNexus_Patients` | `DYNAMODB_PATIENTS_TABLE` | `patient_id` (S) | — | Patient demographics, care team, status, latest vitals & AI risk score |
| `careNexus_Vitals` | `DYNAMODB_VITALS_TABLE` | `patient_id` (S) | `recorded_at` (S) | Time-series vital readings and AI triage outputs |
| `careNexus_Alerts` | `DYNAMODB_ALERTS_TABLE` | `alert_id` (S) | — | Triggered alerts, severity, workflow status, resolution notes |
| `careNexus_Rules` | `DYNAMODB_RULES_TABLE` | `rule_id` (S) | — | Global and patient-specific clinical threshold rules |
| `careNexus_Notifications` | `DYNAMODB_NOTIFICATIONS_TABLE` | `notification_id` (S) | — | Audit log of Amazon SNS dispatches & simulated notifications |

### Create DynamoDB Tables (AWS CLI)

```bash
REGION="us-east-1"

aws dynamodb create-table --region $REGION \
  --table-name careNexus_Patients \
  --attribute-definitions AttributeName=patient_id,AttributeType=S \
  --key-schema AttributeName=patient_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name careNexus_Vitals \
  --attribute-definitions AttributeName=patient_id,AttributeType=S AttributeName=recorded_at,AttributeType=S \
  --key-schema AttributeName=patient_id,KeyType=HASH AttributeName=recorded_at,KeyType=RANGE \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name careNexus_Alerts \
  --attribute-definitions AttributeName=alert_id,AttributeType=S \
  --key-schema AttributeName=alert_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name careNexus_Rules \
  --attribute-definitions AttributeName=rule_id,AttributeType=S \
  --key-schema AttributeName=rule_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name careNexus_Notifications \
  --attribute-definitions AttributeName=notification_id,AttributeType=S \
  --key-schema AttributeName=notification_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST
```

---

## 7. IAM Role & Permission Requirements

1. Create an IAM Role trusted by **EC2** (e.g., `careNexus-EC2-Role`).
2. Attach a custom policy using [iam-policy.json](./iam-policy.json), replacing `YOUR_REGION` and `YOUR_ACCOUNT_ID` with your values.
3. Attach the resulting IAM Instance Profile to your EC2 instance.
4. **Do NOT create IAM access keys or store credentials in `.env` or code.**

---

## 8. Amazon SNS Topic Configuration

```bash
# 1. Create the SNS topic
aws sns create-topic --region us-east-1 --name careNexus-patient-alerts

# 2. Subscribe an email or SMS endpoint (replace values)
aws sns subscribe --region us-east-1 \
  --topic-arn arn:aws:sns:us-east-1:YOUR_ACCOUNT_ID:careNexus-patient-alerts \
  --protocol email \
  --notification-endpoint oncall-care@example.com
```

Confirm the subscription link sent to the email inbox, then set `SNS_TOPIC_ARN` in the EC2 environment.

---

## 9. Local Installation & Execution

```powershell
# 1. Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run careNexus (auto-detects AWS; runs in persistent Local Demo Mode if AWS is unavailable)
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

---

## 10. Environment Variables (Non-Secret Only)

| Variable | Default | Description |
|---|---|---|
| `CARE_NEXUS_MODE` | `auto` | `auto` (use AWS if reachable else local), `local` (force demo mode), `aws` (prefer AWS) |
| `AWS_REGION` | `us-east-1` | AWS region for DynamoDB and SNS |
| `DYNAMODB_PATIENTS_TABLE` | `careNexus_Patients` | Patients table name |
| `DYNAMODB_VITALS_TABLE` | `careNexus_Vitals` | Vitals table name |
| `DYNAMODB_ALERTS_TABLE` | `careNexus_Alerts` | Alerts table name |
| `DYNAMODB_RULES_TABLE` | `careNexus_Rules` | Trigger rules table name |
| `DYNAMODB_NOTIFICATIONS_TABLE` | `careNexus_Notifications` | Notifications log table name |
| `SNS_TOPIC_ARN` | *(empty)* | Amazon SNS topic ARN for live alerts |
| `HOST` | `127.0.0.1` | Bind host (`0.0.0.0` on EC2 behind Nginx/ALB) |
| `PORT` | `5000` | Server port |

---

## 11. Amazon EC2 Deployment Steps

1. Launch an **Amazon Linux 2023** or **Ubuntu 22.04** EC2 instance (`t3.small` or higher).
2. Attach the `careNexus-EC2-Role` **IAM Instance Profile**.
3. Configure Security Group: allow inbound `22` (SSH from your IP) and `80`/`443` (or `5000` for testing).
4. SSH into the instance and deploy:

```bash
sudo apt update && sudo apt install -y python3-venv python3-pip git
git clone <your-repo-url> careNexus
cd careNexus
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env with your AWS_REGION, table names, SNS_TOPIC_ARN, and HOST=0.0.0.0

# Run with Gunicorn (production WSGI server)
gunicorn -w 2 -b 0.0.0.0:5000 app:app
```

For persistent background operation, run Gunicorn via a `systemd` service behind Nginx/HTTPS.

---

## 12. Testing Instructions

- **Health check:** `GET http://127.0.0.1:5000/api/health`
- **System diagnostics:** `GET http://127.0.0.1:5000/api/system/status`
- **End-to-end trigger test:** Open `/vitals`, choose a patient, and click **Hypoxemia Event** → verify AI Risk Score updates, a new alert appears on `/alerts`, and a simulated SNS dispatch appears on `/notifications`.
- **Persistence test:** Restart `python app.py` and confirm created patients, rules, alerts, and notifications remain intact in `instance/demo_data.json`.
- **Note on AWS testing:** AWS DynamoDB and SNS integration is implemented with Boto3 and verified structurally; live cloud execution requires your AWS account tables, SNS topic, and EC2 IAM Instance Profile.
