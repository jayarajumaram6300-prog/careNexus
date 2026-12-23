"""
careNexus - Care Connect AI Intelligence Patient Trigger Alert Notification Platform
Single-file Flask backend integrating Amazon DynamoDB, Amazon SNS, and AWS IAM
(via Boto3 default credential provider chain) with a persistent Local Demo Mode.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import random
import threading
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from flask import Flask, jsonify, render_template, request

# ---------------------------------------------------------------------------
# Logging & App Configuration
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] careNexus: %(message)s",
)
logger = logging.getLogger("careNexus")

BASE_DIR = Path(__file__).resolve().parent
_SEED_DATA_PATH = BASE_DIR / "instance" / "demo_data.json"
if os.getenv("VERCEL"):
    INSTANCE_DIR = Path("/tmp/carenexus_instance")
else:
    INSTANCE_DIR = BASE_DIR / "instance"
DEMO_DATA_PATH = INSTANCE_DIR / "demo_data.json"
INSTANCE_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)
app.config["JSON_SORT_KEYS"] = False

# Non-secret environment configuration (NEVER hardcode AWS access/secret keys)
CARE_NEXUS_MODE = os.getenv("CARE_NEXUS_MODE", "auto").strip().lower()
AWS_REGION = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "us-east-1")).strip()
SNS_TOPIC_ARN = os.getenv("SNS_TOPIC_ARN", "").strip()

TABLE_NAMES = {
    "patients": os.getenv("DYNAMODB_PATIENTS_TABLE", "careNexus_Patients").strip(),
    "vitals": os.getenv("DYNAMODB_VITALS_TABLE", "careNexus_Vitals").strip(),
    "alerts": os.getenv("DYNAMODB_ALERTS_TABLE", "careNexus_Alerts").strip(),
    "rules": os.getenv("DYNAMODB_RULES_TABLE", "careNexus_Rules").strip(),
    "notifications": os.getenv(
        "DYNAMODB_NOTIFICATIONS_TABLE", "careNexus_Notifications"
    ).strip(),
}

VALID_SEVERITIES = {"critical", "high", "medium", "low"}
VALID_ALERT_STATUSES = {"open", "acknowledged", "escalated", "resolved"}
VALID_PATIENT_STATUSES = {"stable", "monitoring", "critical", "discharged"}
VALID_METRICS = {
    "heart_rate",
    "spo2",
    "bp_systolic",
    "bp_diastolic",
    "temperature",
    "respiratory_rate",
    "blood_glucose",
}
VALID_OPERATORS = {">", ">=", "<", "<="}

METRIC_LABELS = {
    "heart_rate": ("Heart Rate", "bpm"),
    "spo2": ("SpO2", "%"),
    "bp_systolic": ("Systolic BP", "mmHg"),
    "bp_diastolic": ("Diastolic BP", "mmHg"),
    "temperature": ("Temperature", "°C"),
    "respiratory_rate": ("Respiratory Rate", "/min"),
    "blood_glucose": ("Blood Glucose", "mg/dL"),
}

_data_lock = threading.RLock()


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat(timespec="seconds")


def gen_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def to_dynamo_value(val: Any) -> Any:
    """Recursively convert floats to Decimal for DynamoDB compatibility."""
    if isinstance(val, bool):
        return val
    if isinstance(val, float):
        return Decimal(str(round(val, 2)))
    if isinstance(val, dict):
        return {k: to_dynamo_value(v) for k, v in val.items() if v is not None}
    if isinstance(val, list):
        return [to_dynamo_value(v) for v in val]
    return val


def from_dynamo_value(val: Any) -> Any:
    """Recursively convert DynamoDB Decimals back to int/float for JSON responses."""
    if isinstance(val, Decimal):
        return int(val) if val % 1 == 0 else float(val)
    if isinstance(val, dict):
        return {k: from_dynamo_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [from_dynamo_value(v) for v in val]
    return val


def safe_float(value: Any, field: str, min_val: float, max_val: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"'{field}' must be a valid number.")
    if num < min_val or num > max_val:
        raise ValueError(f"'{field}' must be between {min_val} and {max_val}.")
    return round(num, 2)


def safe_int(value: Any, field: str, min_val: int, max_val: int) -> int:
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        raise ValueError(f"'{field}' must be a valid integer.")
    if num < min_val or num > max_val:
        raise ValueError(f"'{field}' must be between {min_val} and {max_val}.")
    return num


# ---------------------------------------------------------------------------
# Realistic Seed Data for Local Demo Mode
# ---------------------------------------------------------------------------


def build_default_demo_data() -> dict[str, Any]:
    now = utc_now()

    def ts(minutes_ago: int) -> str:
        return (now - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")

    rules = [
        {
            "rule_id": "RUL-1001",
            "name": "Critical Hypoxemia (SpO2 < 90%)",
            "patient_id": "ALL",
            "metric": "spo2",
            "operator": "<",
            "threshold": 90,
            "severity": "critical",
            "notify_channel": "SNS + Rapid Response Pager",
            "ai_guidance": "Initiate immediate supplemental oxygen titration, check sensor placement, and alert attending physician for bedside reassessment.",
            "active": True,
            "created_at": ts(4320),
            "updated_at": ts(1440),
        },
        {
            "rule_id": "RUL-1002",
            "name": "Severe Tachycardia (HR > 130 bpm)",
            "patient_id": "ALL",
            "metric": "heart_rate",
            "operator": ">",
            "threshold": 130,
            "severity": "critical",
            "notify_channel": "SNS + Cardiology On-Call",
            "ai_guidance": "Obtain 12-lead ECG immediately, assess hemodynamic stability, evaluate for arrhythmia, fever, or pain triggers.",
            "active": True,
            "created_at": ts(4320),
            "updated_at": ts(1200),
        },
        {
            "rule_id": "RUL-1003",
            "name": "Hypertensive Crisis (Systolic ≥ 180 mmHg)",
            "patient_id": "ALL",
            "metric": "bp_systolic",
            "operator": ">=",
            "threshold": 180,
            "severity": "high",
            "notify_channel": "SNS + Attending Physician",
            "ai_guidance": "Repeat manual cuff reading in 5 minutes, screen for chest pain, headache, or vision changes, and review antihypertensive plan.",
            "active": True,
            "created_at": ts(4320),
            "updated_at": ts(1080),
        },
        {
            "rule_id": "RUL-1004",
            "name": "Elevated Fever / Sepsis Watch (Temp ≥ 38.5°C)",
            "patient_id": "ALL",
            "metric": "temperature",
            "operator": ">=",
            "threshold": 38.5,
            "severity": "medium",
            "notify_channel": "SNS + Triage Nurse",
            "ai_guidance": "Perform focused infection screening, evaluate heart rate and respiratory trend for early sepsis criteria, and consider blood cultures.",
            "active": True,
            "created_at": ts(4320),
            "updated_at": ts(900),
        },
        {
            "rule_id": "RUL-1005",
            "name": "Hypoglycemia Trigger (Glucose < 70 mg/dL)",
            "patient_id": "ALL",
            "metric": "blood_glucose",
            "operator": "<",
            "threshold": 70,
            "severity": "high",
            "notify_channel": "SNS + Diabetes Care Team",
            "ai_guidance": "Confirm capillary glucose immediately, administer fast-acting carbohydrate if alert, and recheck in 15 minutes.",
            "active": True,
            "created_at": ts(4000),
            "updated_at": ts(720),
        },
        {
            "rule_id": "RUL-1006",
            "name": "Tachypnea Warning (RR > 24 /min)",
            "patient_id": "ALL",
            "metric": "respiratory_rate",
            "operator": ">",
            "threshold": 24,
            "severity": "high",
            "notify_channel": "SNS + Respiratory Therapy",
            "ai_guidance": "Assess work of breathing, auscultate lung fields, correlate with SpO2 trend, and prepare escalation pathway.",
            "active": True,
            "created_at": ts(3800),
            "updated_at": ts(600),
        },
        {
            "rule_id": "RUL-1007",
            "name": "Bradycardia Watch (HR < 50 bpm)",
            "patient_id": "ALL",
            "metric": "heart_rate",
            "operator": "<",
            "threshold": 50,
            "severity": "medium",
            "notify_channel": "SNS + Triage Nurse",
            "ai_guidance": "Verify rhythm strip, check for beta-blocker or sedative administration, and assess for dizziness or hypotension.",
            "active": True,
            "created_at": ts(3500),
            "updated_at": ts(500),
        },
    ]

    patients = [
        {
            "patient_id": "PAT-101",
            "full_name": "Eleanor Vance",
            "age": 68,
            "gender": "Female",
            "ward": "ICU-2A",
            "condition": "COPD Exacerbation & Pneumonia",
            "assigned_physician": "Dr. Maya Patel",
            "care_coordinator": "Nurse Liam Ortiz",
            "contact_phone": "+1-555-0142",
            "emergency_contact": "David Vance (+1-555-0143)",
            "status": "critical",
            "risk_score": 86,
            "risk_level": "critical",
            "latest_vitals": {
                "heart_rate": 124,
                "spo2": 87,
                "bp_systolic": 146,
                "bp_diastolic": 88,
                "temperature": 38.7,
                "respiratory_rate": 27,
                "blood_glucose": 142,
                "recorded_at": ts(8),
                "source": "bedside",
            },
            "ai_summary": "High respiratory deterioration risk: concurrent hypoxemia (SpO2 87%), tachypnea (27/min), and febrile response suggest worsening COPD flare.",
            "created_at": ts(10080),
            "updated_at": ts(8),
        },
        {
            "patient_id": "PAT-102",
            "full_name": "Marcus Chen",
            "age": 59,
            "gender": "Male",
            "ward": "Cardio-4B",
            "condition": "Uncontrolled Hypertension & AFib",
            "assigned_physician": "Dr. Hannah Brooks",
            "care_coordinator": "Nurse Priya Nair",
            "contact_phone": "+1-555-0188",
            "emergency_contact": "Grace Chen (+1-555-0189)",
            "status": "monitoring",
            "risk_score": 68,
            "risk_level": "high",
            "latest_vitals": {
                "heart_rate": 134,
                "spo2": 95,
                "bp_systolic": 184,
                "bp_diastolic": 106,
                "temperature": 37.1,
                "respiratory_rate": 19,
                "blood_glucose": 118,
                "recorded_at": ts(22),
                "source": "wearable",
            },
            "ai_summary": "Elevated cardiovascular strain: systolic surge to 184 mmHg paired with tachycardia (134 bpm) warrants prompt ECG and medication review.",
            "created_at": ts(8640),
            "updated_at": ts(22),
        },
        {
            "patient_id": "PAT-103",
            "full_name": "Sophia Morales",
            "age": 42,
            "gender": "Female",
            "ward": "Endo-3C",
            "condition": "Type 1 Diabetes (CGM Connected)",
            "assigned_physician": "Dr. Omar Hassan",
            "care_coordinator": "Nurse Liam Ortiz",
            "contact_phone": "+1-555-0211",
            "emergency_contact": "Carlos Morales (+1-555-0212)",
            "status": "monitoring",
            "risk_score": 49,
            "risk_level": "elevated",
            "latest_vitals": {
                "heart_rate": 96,
                "spo2": 98,
                "bp_systolic": 116,
                "bp_diastolic": 74,
                "temperature": 36.8,
                "respiratory_rate": 16,
                "blood_glucose": 64,
                "recorded_at": ts(38),
                "source": "wearable",
            },
            "ai_summary": "Acute glycemic dip detected (64 mg/dL). Early intervention advised to prevent symptomatic hypoglycemia.",
            "created_at": ts(14400),
            "updated_at": ts(38),
        },
        {
            "patient_id": "PAT-104",
            "full_name": "Arthur Jenkins",
            "age": 74,
            "gender": "Male",
            "ward": "Neuro-5A",
            "condition": "Post-Stroke Recovery",
            "assigned_physician": "Dr. Hannah Brooks",
            "care_coordinator": "Nurse Clara Kim",
            "contact_phone": "+1-555-0264",
            "emergency_contact": "Helen Jenkins (+1-555-0265)",
            "status": "stable",
            "risk_score": 21,
            "risk_level": "normal",
            "latest_vitals": {
                "heart_rate": 72,
                "spo2": 97,
                "bp_systolic": 128,
                "bp_diastolic": 78,
                "temperature": 36.7,
                "respiratory_rate": 15,
                "blood_glucose": 106,
                "recorded_at": ts(55),
                "source": "manual",
            },
            "ai_summary": "Hemodynamics and oxygenation remain within target recovery bounds over the last 24 hours.",
            "created_at": ts(20160),
            "updated_at": ts(55),
        },
        {
            "patient_id": "PAT-105",
            "full_name": "Aisha Rahman",
            "age": 51,
            "gender": "Female",
            "ward": "HomeRPM-1",
            "condition": "Post-Op Cardiac Rehabilitation",
            "assigned_physician": "Dr. Maya Patel",
            "care_coordinator": "Nurse Priya Nair",
            "contact_phone": "+1-555-0301",
            "emergency_contact": "Tariq Rahman (+1-555-0302)",
            "status": "stable",
            "risk_score": 16,
            "risk_level": "normal",
            "latest_vitals": {
                "heart_rate": 68,
                "spo2": 99,
                "bp_systolic": 120,
                "bp_diastolic": 76,
                "temperature": 36.6,
                "respiratory_rate": 14,
                "blood_glucose": 98,
                "recorded_at": ts(74),
                "source": "wearable",
            },
            "ai_summary": "Stable home telemetry trends; resting heart rate and oxygen saturation are optimal for phase II rehab.",
            "created_at": ts(11520),
            "updated_at": ts(74),
        },
        {
            "patient_id": "PAT-106",
            "full_name": "Daniel Kowalski",
            "age": 63,
            "gender": "Male",
            "ward": "StepDown-2C",
            "condition": "Post-Sepsis Observation",
            "assigned_physician": "Dr. Omar Hassan",
            "care_coordinator": "Nurse Clara Kim",
            "contact_phone": "+1-555-0355",
            "emergency_contact": "Nina Kowalski (+1-555-0356)",
            "status": "monitoring",
            "risk_score": 44,
            "risk_level": "elevated",
            "latest_vitals": {
                "heart_rate": 102,
                "spo2": 94,
                "bp_systolic": 112,
                "bp_diastolic": 70,
                "temperature": 38.6,
                "respiratory_rate": 21,
                "blood_glucose": 134,
                "recorded_at": ts(90),
                "source": "bedside",
            },
            "ai_summary": "Recurrent low-grade temperature spike (38.6°C) with mild tachycardia; monitor lactate and urine output trend.",
            "created_at": ts(5760),
            "updated_at": ts(90),
        },
    ]

    vitals = [
        {
            "reading_id": "VIT-9001",
            "patient_id": "PAT-101",
            "recorded_at": ts(8),
            "source": "bedside",
            "heart_rate": 124,
            "spo2": 87,
            "bp_systolic": 146,
            "bp_diastolic": 88,
            "temperature": 38.7,
            "respiratory_rate": 27,
            "blood_glucose": 142,
            "symptoms": "Shortness of breath, productive cough",
            "ai_risk_score": 86,
            "ai_risk_level": "critical",
            "ai_flags": ["SpO2 < 90%", "RR > 24 /min", "Temp ≥ 38.5°C"],
            "triggered_rule_ids": ["RUL-1001", "RUL-1004", "RUL-1006"],
        },
        {
            "reading_id": "VIT-9002",
            "patient_id": "PAT-101",
            "recorded_at": ts(140),
            "source": "bedside",
            "heart_rate": 112,
            "spo2": 91,
            "bp_systolic": 138,
            "bp_diastolic": 84,
            "temperature": 38.2,
            "respiratory_rate": 22,
            "blood_glucose": 136,
            "symptoms": "Mild wheezing",
            "ai_risk_score": 52,
            "ai_risk_level": "elevated",
            "ai_flags": ["Mild hypoxemia trend", "Borderline tachycardia"],
            "triggered_rule_ids": [],
        },
        {
            "reading_id": "VIT-9003",
            "patient_id": "PAT-102",
            "recorded_at": ts(22),
            "source": "wearable",
            "heart_rate": 134,
            "spo2": 95,
            "bp_systolic": 184,
            "bp_diastolic": 106,
            "temperature": 37.1,
            "respiratory_rate": 19,
            "blood_glucose": 118,
            "symptoms": "Palpitations, mild headache",
            "ai_risk_score": 68,
            "ai_risk_level": "high",
            "ai_flags": ["HR > 130 bpm", "Systolic BP ≥ 180 mmHg"],
            "triggered_rule_ids": ["RUL-1002", "RUL-1003"],
        },
        {
            "reading_id": "VIT-9004",
            "patient_id": "PAT-103",
            "recorded_at": ts(38),
            "source": "wearable",
            "heart_rate": 96,
            "spo2": 98,
            "bp_systolic": 116,
            "bp_diastolic": 74,
            "temperature": 36.8,
            "respiratory_rate": 16,
            "blood_glucose": 64,
            "symptoms": "Lightheadedness, sweating",
            "ai_risk_score": 49,
            "ai_risk_level": "elevated",
            "ai_flags": ["Blood Glucose < 70 mg/dL"],
            "triggered_rule_ids": ["RUL-1005"],
        },
        {
            "reading_id": "VIT-9005",
            "patient_id": "PAT-104",
            "recorded_at": ts(55),
            "source": "manual",
            "heart_rate": 72,
            "spo2": 97,
            "bp_systolic": 128,
            "bp_diastolic": 78,
            "temperature": 36.7,
            "respiratory_rate": 15,
            "blood_glucose": 106,
            "symptoms": "None",
            "ai_risk_score": 21,
            "ai_risk_level": "normal",
            "ai_flags": [],
            "triggered_rule_ids": [],
        },
        {
            "reading_id": "VIT-9006",
            "patient_id": "PAT-105",
            "recorded_at": ts(74),
            "source": "wearable",
            "heart_rate": 68,
            "spo2": 99,
            "bp_systolic": 120,
            "bp_diastolic": 76,
            "temperature": 36.6,
            "respiratory_rate": 14,
            "blood_glucose": 98,
            "symptoms": "None",
            "ai_risk_score": 16,
            "ai_risk_level": "normal",
            "ai_flags": [],
            "triggered_rule_ids": [],
        },
        {
            "reading_id": "VIT-9007",
            "patient_id": "PAT-106",
            "recorded_at": ts(90),
            "source": "bedside",
            "heart_rate": 102,
            "spo2": 94,
            "bp_systolic": 112,
            "bp_diastolic": 70,
            "temperature": 38.6,
            "respiratory_rate": 21,
            "blood_glucose": 134,
            "symptoms": "Chills, fatigue",
            "ai_risk_score": 44,
            "ai_risk_level": "elevated",
            "ai_flags": ["Temp ≥ 38.5°C"],
            "triggered_rule_ids": ["RUL-1004"],
        },
    ]

    alerts = [
        {
            "alert_id": "ALT-5001",
            "patient_id": "PAT-101",
            "patient_name": "Eleanor Vance",
            "ward": "ICU-2A",
            "rule_id": "RUL-1001",
            "title": "Critical Hypoxemia (SpO2 < 90%)",
            "description": "Bedside sensor reported SpO2 at 87% (threshold < 90%) alongside elevated respiratory rate (27/min).",
            "severity": "critical",
            "status": "open",
            "metric": "spo2",
            "observed_value": "87%",
            "threshold_value": "< 90%",
            "ai_risk_score": 86,
            "ai_recommendation": "Initiate immediate supplemental oxygen titration, verify probe integrity, and escalate to Rapid Response Team.",
            "assigned_to": "Dr. Maya Patel",
            "acknowledged_by": "",
            "resolution_notes": "",
            "sns_message_id": "sim-sns-8a1f3d21",
            "created_at": ts(8),
            "updated_at": ts(8),
            "resolved_at": "",
        },
        {
            "alert_id": "ALT-5002",
            "patient_id": "PAT-102",
            "patient_name": "Marcus Chen",
            "ward": "Cardio-4B",
            "rule_id": "RUL-1003",
            "title": "Hypertensive Crisis (Systolic ≥ 180 mmHg)",
            "description": "Wearable monitor captured systolic BP of 184 mmHg with concurrent tachycardia (134 bpm).",
            "severity": "high",
            "status": "acknowledged",
            "metric": "bp_systolic",
            "observed_value": "184 mmHg",
            "threshold_value": "≥ 180 mmHg",
            "ai_risk_score": 68,
            "ai_recommendation": "Repeat manual cuff reading in 5 minutes and prepare 12-lead ECG review with attending physician.",
            "assigned_to": "Dr. Hannah Brooks",
            "acknowledged_by": "Nurse Priya Nair",
            "resolution_notes": "",
            "sns_message_id": "sim-sns-4b7e2c90",
            "created_at": ts(22),
            "updated_at": ts(16),
            "resolved_at": "",
        },
        {
            "alert_id": "ALT-5003",
            "patient_id": "PAT-103",
            "patient_name": "Sophia Morales",
            "ward": "Endo-3C",
            "rule_id": "RUL-1005",
            "title": "Hypoglycemia Trigger (Glucose < 70 mg/dL)",
            "description": "CGM stream detected blood glucose dropping to 64 mg/dL with lightheadedness reported.",
            "severity": "high",
            "status": "escalated",
            "metric": "blood_glucose",
            "observed_value": "64 mg/dL",
            "threshold_value": "< 70 mg/dL",
            "ai_risk_score": 49,
            "ai_recommendation": "Confirm capillary glucose immediately, administer fast-acting carbohydrate, and re-evaluate insulin infusion rate.",
            "assigned_to": "Dr. Omar Hassan",
            "acknowledged_by": "Nurse Liam Ortiz",
            "resolution_notes": "Escalated to Diabetes Care Team for rapid basal adjustment.",
            "sns_message_id": "sim-sns-2f9d1a55",
            "created_at": ts(38),
            "updated_at": ts(29),
            "resolved_at": "",
        },
        {
            "alert_id": "ALT-5004",
            "patient_id": "PAT-106",
            "patient_name": "Daniel Kowalski",
            "ward": "StepDown-2C",
            "rule_id": "RUL-1004",
            "title": "Elevated Fever / Sepsis Watch (Temp ≥ 38.5°C)",
            "description": "Core temperature rose to 38.6°C during post-sepsis observation window.",
            "severity": "medium",
            "status": "open",
            "metric": "temperature",
            "observed_value": "38.6°C",
            "threshold_value": "≥ 38.5°C",
            "ai_risk_score": 44,
            "ai_recommendation": "Screen sepsis bundle criteria and repeat temperature & WBC trend check.",
            "assigned_to": "Nurse Clara Kim",
            "acknowledged_by": "",
            "resolution_notes": "",
            "sns_message_id": "sim-sns-7c3e9f14",
            "created_at": ts(90),
            "updated_at": ts(90),
            "resolved_at": "",
        },
        {
            "alert_id": "ALT-5005",
            "patient_id": "PAT-102",
            "patient_name": "Marcus Chen",
            "ward": "Cardio-4B",
            "rule_id": "RUL-1002",
            "title": "Severe Tachycardia (HR > 130 bpm)",
            "description": "Earlier heart rate burst reached 136 bpm; stabilized following beta-blocker dose.",
            "severity": "critical",
            "status": "resolved",
            "metric": "heart_rate",
            "observed_value": "136 bpm",
            "threshold_value": "> 130 bpm",
            "ai_risk_score": 71,
            "ai_recommendation": "Verify rhythm strip and monitor rate control over next 2 hours.",
            "assigned_to": "Dr. Hannah Brooks",
            "acknowledged_by": "Dr. Hannah Brooks",
            "resolution_notes": "Administered prescribed rate-control medication; HR trending down steadily.",
            "sns_message_id": "sim-sns-6a2b8e07",
            "created_at": ts(320),
            "updated_at": ts(260),
            "resolved_at": ts(260),
        },
    ]

    notifications = [
        {
            "notification_id": "NTF-8001",
            "alert_id": "ALT-5001",
            "patient_id": "PAT-101",
            "patient_name": "Eleanor Vance",
            "channel": "SNS-Simulated",
            "topic_arn": SNS_TOPIC_ARN or "local://careNexus-patient-alerts",
            "severity": "critical",
            "subject": "[CRITICAL] careNexus Alert: Eleanor Vance (SpO2 87%)",
            "message": "Patient Eleanor Vance (PAT-101, ICU-2A) triggered Critical Hypoxemia: SpO2 87% (< 90%). AI Risk Score: 86/100. Action: Initiate supplemental oxygen titration and alert attending physician.",
            "delivery_status": "SIMULATED_DELIVERED",
            "sns_message_id": "sim-sns-8a1f3d21",
            "mode": "local_demo",
            "created_at": ts(8),
        },
        {
            "notification_id": "NTF-8002",
            "alert_id": "ALT-5002",
            "patient_id": "PAT-102",
            "patient_name": "Marcus Chen",
            "channel": "SNS-Simulated",
            "topic_arn": SNS_TOPIC_ARN or "local://careNexus-patient-alerts",
            "severity": "high",
            "subject": "[HIGH] careNexus Alert: Marcus Chen (Systolic BP 184 mmHg)",
            "message": "Patient Marcus Chen (PAT-102, Cardio-4B) triggered Hypertensive Crisis: BP 184/106 mmHg. AI Risk Score: 68/100. Action: Repeat cuff reading and obtain 12-lead ECG.",
            "delivery_status": "SIMULATED_DELIVERED",
            "sns_message_id": "sim-sns-4b7e2c90",
            "mode": "local_demo",
            "created_at": ts(22),
        },
        {
            "notification_id": "NTF-8003",
            "alert_id": "ALT-5003",
            "patient_id": "PAT-103",
            "patient_name": "Sophia Morales",
            "channel": "SNS-Simulated",
            "topic_arn": SNS_TOPIC_ARN or "local://careNexus-patient-alerts",
            "severity": "high",
            "subject": "[HIGH] careNexus Alert: Sophia Morales (Glucose 64 mg/dL)",
            "message": "Patient Sophia Morales (PAT-103, Endo-3C) triggered Hypoglycemia alert: 64 mg/dL (< 70 mg/dL). AI Risk Score: 49/100. Escalated to Diabetes Care Team.",
            "delivery_status": "SIMULATED_DELIVERED",
            "sns_message_id": "sim-sns-2f9d1a55",
            "mode": "local_demo",
            "created_at": ts(38),
        },
        {
            "notification_id": "NTF-8004",
            "alert_id": "ALT-5004",
            "patient_id": "PAT-106",
            "patient_name": "Daniel Kowalski",
            "channel": "SNS-Simulated",
            "topic_arn": SNS_TOPIC_ARN or "local://careNexus-patient-alerts",
            "severity": "medium",
            "subject": "[MEDIUM] careNexus Alert: Daniel Kowalski (Temp 38.6°C)",
            "message": "Patient Daniel Kowalski (PAT-106, StepDown-2C) triggered Fever / Sepsis Watch: 38.6°C (≥ 38.5°C). AI Risk Score: 44/100.",
            "delivery_status": "SIMULATED_DELIVERED",
            "sns_message_id": "sim-sns-7c3e9f14",
            "mode": "local_demo",
            "created_at": ts(90),
        },
    ]

    return {
        "meta": {
            "app": "careNexus",
            "schema_version": 1,
            "last_seeded_at": iso_now(),
        },
        "patients": patients,
        "vitals": vitals,
        "alerts": alerts,
        "rules": rules,
        "notifications": notifications,
    }


# ---------------------------------------------------------------------------
# Data Store Layer: AWS DynamoDB/SNS vs Local Persistent JSON Demo Mode
# ---------------------------------------------------------------------------


class CareNexusBackend:
    """
    Unified persistence and notification layer.
    - AWS mode: uses Boto3 default credential chain (IAM Instance Profile on EC2),
      Amazon DynamoDB tables, and Amazon SNS topic publishing.
    - Local Demo mode: persists all data atomically in instance/demo_data.json
      and simulates Amazon SNS delivery with detailed logs.
    """

    def __init__(self) -> None:
        self.mode = "local_demo"
        self.aws_status_message = "Running in Local Demo Mode."
        self.aws_account_id: str | None = None
        self.dynamodb = None
        self.sns = None
        self.tables: dict[str, Any] = {}
        self._init_storage()

    def _init_storage(self) -> None:
        if CARE_NEXUS_MODE == "local":
            self.mode = "local_demo"
            self.aws_status_message = (
                "CARE_NEXUS_MODE=local configured; using persistent JSON storage."
            )
            self._ensure_local_file()
            return

        # Attempt AWS initialization using Boto3's default credential chain (no hardcoded keys)
        try:
            sts = boto3.client("sts", region_name=AWS_REGION)
            identity = sts.get_caller_identity()
            self.aws_account_id = identity.get("Account")
            ddb = boto3.resource("dynamodb", region_name=AWS_REGION)

            # Verify primary tables exist and are reachable
            verified_tables: dict[str, Any] = {}
            for key, name in TABLE_NAMES.items():
                tbl = ddb.Table(name)
                tbl.load()
                verified_tables[key] = tbl

            self.dynamodb = ddb
            self.tables = verified_tables
            self.sns = boto3.client("sns", region_name=AWS_REGION)
            self.mode = "aws"
            self.aws_status_message = (
                f"Connected to AWS DynamoDB ({AWS_REGION}) via IAM default credential chain."
            )
            logger.info(self.aws_status_message)
        except (NoCredentialsError, ClientError, BotoCoreError) as exc:
            if CARE_NEXUS_MODE == "aws":
                logger.warning(
                    "CARE_NEXUS_MODE=aws requested, but AWS connection failed (%s). "
                    "Falling back to Local Demo Mode to keep application reachable.",
                    type(exc).__name__,
                )
            else:
                logger.info(
                    "AWS resources/credentials not active (%s). Using Local Demo Mode.",
                    type(exc).__name__,
                )
            self.mode = "local_demo"
            self.aws_status_message = (
                f"Local Demo Mode active (AWS unavailable: {type(exc).__name__}). "
                "Data persists in instance/demo_data.json."
            )
            self._ensure_local_file()

    def _ensure_local_file(self) -> None:
        with _data_lock:
            if not DEMO_DATA_PATH.exists():
                if _SEED_DATA_PATH.exists() and _SEED_DATA_PATH != DEMO_DATA_PATH:
                    try:
                        with _SEED_DATA_PATH.open("r", encoding="utf-8") as src:
                            self._save_local(json.load(src))
                            return
                    except (json.JSONDecodeError, OSError):
                        pass
                self._save_local(build_default_demo_data())

    def _load_local(self) -> dict[str, Any]:
        with _data_lock:
            self._ensure_local_file()
            try:
                with DEMO_DATA_PATH.open("r", encoding="utf-8") as fh:
                    return json.load(fh)
            except (json.JSONDecodeError, OSError) as exc:
                logger.error("Corrupted demo_data.json (%s); re-seeding.", exc)
                data = build_default_demo_data()
                self._save_local(data)
                return data

    def _save_local(self, data: dict[str, Any]) -> None:
        with _data_lock:
            tmp_path = DEMO_DATA_PATH.with_suffix(".tmp")
            with tmp_path.open("w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, ensure_ascii=False)
            tmp_path.replace(DEMO_DATA_PATH)

    def reset_demo_data(self) -> dict[str, Any]:
        if self.mode == "aws":
            raise RuntimeError("Reset demo data is disabled in AWS production mode.")
        fresh = build_default_demo_data()
        self._save_local(fresh)
        return fresh

    def status(self) -> dict[str, Any]:
        return {
            "app": "careNexus",
            "mode": self.mode,
            "configured_mode": CARE_NEXUS_MODE,
            "aws_region": AWS_REGION,
            "aws_account_configured": bool(self.aws_account_id),
            "sns_topic_arn": SNS_TOPIC_ARN or "local://careNexus-patient-alerts (simulated)",
            "sns_live": self.mode == "aws" and bool(SNS_TOPIC_ARN),
            "dynamodb_tables": TABLE_NAMES,
            "local_storage_path": (
                str(DEMO_DATA_PATH.relative_to(BASE_DIR)).replace("\\", "/")
                if DEMO_DATA_PATH.is_relative_to(BASE_DIR)
                else str(DEMO_DATA_PATH)
            ),
            "status_message": self.aws_status_message,
            "timestamp": iso_now(),
        }

    # --- Generic scan helper for AWS DynamoDB ---
    def _ddb_scan_all(self, table_key: str) -> list[dict[str, Any]]:
        table = self.tables[table_key]
        items: list[dict[str, Any]] = []
        resp = table.scan()
        items.extend(resp.get("Items", []))
        while "LastEvaluatedKey" in resp:
            resp = table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
            items.extend(resp.get("Items", []))
        return [from_dynamo_value(i) for i in items]

    # --- Patients ---
    def list_patients(self) -> list[dict[str, Any]]:
        if self.mode == "aws":
            items = self._ddb_scan_all("patients")
        else:
            items = copy.deepcopy(self._load_local()["patients"])
        items.sort(key=lambda p: (-float(p.get("risk_score", 0)), p.get("full_name", "")))
        return items

    def get_patient(self, patient_id: str) -> dict[str, Any] | None:
        if self.mode == "aws":
            resp = self.tables["patients"].get_item(Key={"patient_id": patient_id})
            item = resp.get("Item")
            return from_dynamo_value(item) if item else None
        for p in self._load_local()["patients"]:
            if p["patient_id"] == patient_id:
                return copy.deepcopy(p)
        return None

    def put_patient(self, patient: dict[str, Any]) -> dict[str, Any]:
        if self.mode == "aws":
            self.tables["patients"].put_item(Item=to_dynamo_value(patient))
        else:
            with _data_lock:
                data = self._load_local()
                idx = next(
                    (i for i, p in enumerate(data["patients"]) if p["patient_id"] == patient["patient_id"]),
                    None,
                )
                if idx is None:
                    data["patients"].append(patient)
                else:
                    data["patients"][idx] = patient
                self._save_local(data)
        return patient

    def delete_patient(self, patient_id: str) -> bool:
        if self.mode == "aws":
            resp = self.tables["patients"].delete_item(
                Key={"patient_id": patient_id}, ReturnValues="ALL_OLD"
            )
            return "Attributes" in resp
        with _data_lock:
            data = self._load_local()
            before = len(data["patients"])
            data["patients"] = [p for p in data["patients"] if p["patient_id"] != patient_id]
            if len(data["patients"]) == before:
                return False
            self._save_local(data)
            return True

    # --- Vitals ---
    def list_vitals(self, patient_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if self.mode == "aws":
            if patient_id:
                resp = self.tables["vitals"].query(
                    KeyConditionExpression=boto3.dynamodb.conditions.Key("patient_id").eq(patient_id),
                    ScanIndexForward=False,
                    Limit=limit,
                )
                items = [from_dynamo_value(i) for i in resp.get("Items", [])]
            else:
                items = self._ddb_scan_all("vitals")
        else:
            items = copy.deepcopy(self._load_local()["vitals"])
            if patient_id:
                items = [v for v in items if v["patient_id"] == patient_id]
        items.sort(key=lambda v: v.get("recorded_at", ""), reverse=True)
        return items[:limit]

    def put_vital(self, vital: dict[str, Any]) -> dict[str, Any]:
        if self.mode == "aws":
            self.tables["vitals"].put_item(Item=to_dynamo_value(vital))
        else:
            with _data_lock:
                data = self._load_local()
                data["vitals"].append(vital)
                self._save_local(data)
        return vital

    # --- Rules ---
    def list_rules(self) -> list[dict[str, Any]]:
        if self.mode == "aws":
            items = self._ddb_scan_all("rules")
        else:
            items = copy.deepcopy(self._load_local()["rules"])
        sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        items.sort(key=lambda r: (sev_rank.get(r.get("severity", "low"), 9), r.get("name", "")))
        return items

    def get_rule(self, rule_id: str) -> dict[str, Any] | None:
        if self.mode == "aws":
            resp = self.tables["rules"].get_item(Key={"rule_id": rule_id})
            item = resp.get("Item")
            return from_dynamo_value(item) if item else None
        for r in self._load_local()["rules"]:
            if r["rule_id"] == rule_id:
                return copy.deepcopy(r)
        return None

    def put_rule(self, rule: dict[str, Any]) -> dict[str, Any]:
        if self.mode == "aws":
            self.tables["rules"].put_item(Item=to_dynamo_value(rule))
        else:
            with _data_lock:
                data = self._load_local()
                idx = next(
                    (i for i, r in enumerate(data["rules"]) if r["rule_id"] == rule["rule_id"]),
                    None,
                )
                if idx is None:
                    data["rules"].append(rule)
                else:
                    data["rules"][idx] = rule
                self._save_local(data)
        return rule

    def delete_rule(self, rule_id: str) -> bool:
        if self.mode == "aws":
            resp = self.tables["rules"].delete_item(
                Key={"rule_id": rule_id}, ReturnValues="ALL_OLD"
            )
            return "Attributes" in resp
        with _data_lock:
            data = self._load_local()
            before = len(data["rules"])
            data["rules"] = [r for r in data["rules"] if r["rule_id"] != rule_id]
            if len(data["rules"]) == before:
                return False
            self._save_local(data)
            return True

    # --- Alerts ---
    def list_alerts(self) -> list[dict[str, Any]]:
        if self.mode == "aws":
            items = self._ddb_scan_all("alerts")
        else:
            items = copy.deepcopy(self._load_local()["alerts"])
        items.sort(key=lambda a: a.get("created_at", ""), reverse=True)
        return items

    def get_alert(self, alert_id: str) -> dict[str, Any] | None:
        if self.mode == "aws":
            resp = self.tables["alerts"].get_item(Key={"alert_id": alert_id})
            item = resp.get("Item")
            return from_dynamo_value(item) if item else None
        for a in self._load_local()["alerts"]:
            if a["alert_id"] == alert_id:
                return copy.deepcopy(a)
        return None

    def put_alert(self, alert: dict[str, Any]) -> dict[str, Any]:
        if self.mode == "aws":
            self.tables["alerts"].put_item(Item=to_dynamo_value(alert))
        else:
            with _data_lock:
                data = self._load_local()
                idx = next(
                    (i for i, a in enumerate(data["alerts"]) if a["alert_id"] == alert["alert_id"]),
                    None,
                )
                if idx is None:
                    data["alerts"].append(alert)
                else:
                    data["alerts"][idx] = alert
                self._save_local(data)
        return alert

    def delete_alert(self, alert_id: str) -> bool:
        if self.mode == "aws":
            resp = self.tables["alerts"].delete_item(
                Key={"alert_id": alert_id}, ReturnValues="ALL_OLD"
            )
            return "Attributes" in resp
        with _data_lock:
            data = self._load_local()
            before = len(data["alerts"])
            data["alerts"] = [a for a in data["alerts"] if a["alert_id"] != alert_id]
            if len(data["alerts"]) == before:
                return False
            self._save_local(data)
            return True

    # --- Notifications (Amazon SNS + Local Simulation) ---
    def list_notifications(self) -> list[dict[str, Any]]:
        if self.mode == "aws":
            items = self._ddb_scan_all("notifications")
        else:
            items = copy.deepcopy(self._load_local()["notifications"])
        items.sort(key=lambda n: n.get("created_at", ""), reverse=True)
        return items

    def delete_notification(self, notification_id: str) -> bool:
        if self.mode == "aws":
            resp = self.tables["notifications"].delete_item(
                Key={"notification_id": notification_id}, ReturnValues="ALL_OLD"
            )
            return "Attributes" in resp
        with _data_lock:
            data = self._load_local()
            before = len(data["notifications"])
            data["notifications"] = [
                n for n in data["notifications"] if n["notification_id"] != notification_id
            ]
            if len(data["notifications"]) == before:
                return False
            self._save_local(data)
            return True

    def dispatch_sns_notification(
        self,
        *,
        subject: str,
        message: str,
        severity: str = "medium",
        alert_id: str = "",
        patient_id: str = "",
        patient_name: str = "System",
    ) -> dict[str, Any]:
        """Publish to Amazon SNS when in AWS mode with SNS_TOPIC_ARN; otherwise simulate locally."""
        clean_subject = subject[:100]  # AWS SNS Subject limit is 100 chars
        notification_id = gen_id("NTF")
        sns_message_id = ""
        delivery_status = "SIMULATED_DELIVERED"
        channel = "SNS-Simulated"
        topic_arn = SNS_TOPIC_ARN or "local://careNexus-patient-alerts"

        if self.mode == "aws" and self.sns and SNS_TOPIC_ARN:
            try:
                resp = self.sns.publish(
                    TopicArn=SNS_TOPIC_ARN,
                    Subject=clean_subject,
                    Message=message,
                    MessageAttributes={
                        "severity": {"DataType": "String", "StringValue": severity},
                        "patient_id": {
                            "DataType": "String",
                            "StringValue": patient_id or "GENERAL",
                        },
                        "alert_id": {
                            "DataType": "String",
                            "StringValue": alert_id or "TEST",
                        },
                    },
                )
                sns_message_id = resp.get("MessageId", "")
                delivery_status = "SENT"
                channel = "Amazon SNS"
                logger.info("Published SNS notification %s (%s)", notification_id, sns_message_id)
            except (ClientError, BotoCoreError) as exc:
                logger.error("SNS publish failed: %s", exc)
                delivery_status = f"FAILED: {type(exc).__name__}"
                channel = "Amazon SNS"
        else:
            sns_message_id = f"sim-sns-{uuid.uuid4().hex[:8]}"
            logger.info("[LOCAL SNS SIM] %s | %s", clean_subject, message)

        record = {
            "notification_id": notification_id,
            "alert_id": alert_id,
            "patient_id": patient_id,
            "patient_name": patient_name,
            "channel": channel,
            "topic_arn": topic_arn,
            "severity": severity,
            "subject": clean_subject,
            "message": message,
            "delivery_status": delivery_status,
            "sns_message_id": sns_message_id,
            "mode": self.mode,
            "created_at": iso_now(),
        }

        if self.mode == "aws":
            self.tables["notifications"].put_item(Item=to_dynamo_value(record))
        else:
            with _data_lock:
                data = self._load_local()
                data["notifications"].append(record)
                self._save_local(data)

        return record


store = CareNexusBackend()


# ---------------------------------------------------------------------------
# AI Clinical Intelligence & Trigger Evaluation Engine
# ---------------------------------------------------------------------------


def _eval_op(value: float, operator: str, threshold: float) -> bool:
    if operator == ">":
        return value > threshold
    if operator == ">=":
        return value >= threshold
    if operator == "<":
        return value < threshold
    if operator == "<=":
        return value <= threshold
    return False


def format_metric_value(metric: str, value: float) -> str:
    _, unit = METRIC_LABELS.get(metric, (metric, ""))
    if metric == "temperature":
        return f"{value:.1f}{unit}"
    return f"{int(round(value))} {unit}".strip() if unit != "%" else f"{int(round(value))}%"


def evaluate_vitals_ai(
    patient: dict[str, Any], vitals: dict[str, Any], rules: list[dict[str, Any]]
) -> dict[str, Any]:
    """
    NEWS2-inspired clinical intelligence scoring + patient-specific trigger rule evaluation.
    Returns risk_score (0-100), risk_level, flags, summary, recommendations, and triggered rules.
    """
    score = 8  # Baseline monitoring risk
    flags: list[str] = []
    recommendations: list[str] = []

    hr = float(vitals["heart_rate"])
    spo2 = float(vitals["spo2"])
    sys_bp = float(vitals["bp_systolic"])
    dia_bp = float(vitals["bp_diastolic"])
    temp = float(vitals["temperature"])
    rr = float(vitals["respiratory_rate"])
    glu = float(vitals["blood_glucose"])
    symptoms = str(vitals.get("symptoms", "")).lower()

    # Oxygenation scoring
    if spo2 < 88:
        score += 32
        flags.append(f"Severe hypoxemia ({int(spo2)}%)")
        recommendations.append("Escalate to immediate oxygen therapy and verify probe placement.")
    elif spo2 < 92:
        score += 22
        flags.append(f"Low SpO2 ({int(spo2)}%)")
        recommendations.append("Increase monitoring frequency and assess airway/oxygen needs.")
    elif spo2 < 95:
        score += 10
        flags.append(f"Borderline SpO2 ({int(spo2)}%)")

    # Heart rate scoring
    if hr >= 130 or hr < 45:
        score += 24
        flags.append(f"Critical heart rate ({int(hr)} bpm)")
        recommendations.append("Obtain 12-lead ECG and evaluate hemodynamic stability.")
    elif hr >= 110 or hr < 52:
        score += 14
        flags.append(f"Abnormal heart rate ({int(hr)} bpm)")
    elif hr >= 98:
        score += 6

    # Blood pressure scoring
    if sys_bp >= 180 or sys_bp < 90 or dia_bp >= 115:
        score += 22
        flags.append(f"Critical BP ({int(sys_bp)}/{int(dia_bp)} mmHg)")
        recommendations.append("Repeat manual cuff measurement in 5 minutes and notify physician.")
    elif sys_bp >= 150 or sys_bp < 100:
        score += 10
        flags.append(f"Elevated/low BP ({int(sys_bp)}/{int(dia_bp)} mmHg)")

    # Respiratory rate scoring
    if rr >= 26 or rr < 10:
        score += 22
        flags.append(f"Abnormal respiratory rate ({int(rr)}/min)")
        recommendations.append("Assess work of breathing and correlate with SpO2 trend.")
    elif rr >= 22:
        score += 10
        flags.append(f"Elevated respiratory rate ({int(rr)}/min)")

    # Temperature scoring
    if temp >= 39.0 or temp < 35.5:
        score += 18
        flags.append(f"Critical temperature ({temp:.1f}°C)")
        recommendations.append("Trigger sepsis screening protocol and consider blood cultures.")
    elif temp >= 38.0:
        score += 11
        flags.append(f"Fever detected ({temp:.1f}°C)")

    # Blood glucose scoring
    if glu < 65 or glu >= 300:
        score += 20
        flags.append(f"Critical blood glucose ({int(glu)} mg/dL)")
        recommendations.append("Confirm capillary glucose and initiate glycemic intervention.")
    elif glu < 75 or glu >= 220:
        score += 10
        flags.append(f"Out-of-range glucose ({int(glu)} mg/dL)")

    # Symptom NLP weighting
    high_risk_terms = ["chest pain", "shortness of breath", "confusion", "faint", "unresponsive", "cyanosis"]
    matched_symptoms = [t for t in high_risk_terms if t in symptoms]
    if matched_symptoms:
        score += 10
        flags.append(f"Symptom signal: {', '.join(matched_symptoms)}")

    # Age vulnerability adjustment
    if int(patient.get("age", 40)) >= 65 and score >= 30:
        score += 4

    risk_score = max(5, min(99, int(round(score))))
    if risk_score >= 75:
        risk_level = "critical"
    elif risk_score >= 55:
        risk_level = "high"
    elif risk_score >= 35:
        risk_level = "elevated"
    else:
        risk_level = "normal"

    # Evaluate active trigger rules
    triggered_rules: list[dict[str, Any]] = []
    for rule in rules:
        if not rule.get("active", True):
            continue
        scope = rule.get("patient_id", "ALL")
        if scope not in ("ALL", patient.get("patient_id")):
            continue
        metric = rule.get("metric")
        if metric not in vitals:
            continue
        observed = float(vitals[metric])
        threshold = float(rule["threshold"])
        if _eval_op(observed, rule["operator"], threshold):
            triggered_rules.append(
                {
                    "rule": rule,
                    "metric": metric,
                    "observed": observed,
                    "observed_formatted": format_metric_value(metric, observed),
                    "threshold_formatted": f"{rule['operator']} {format_metric_value(metric, threshold)}",
                }
            )

    if flags:
        summary = (
            f"AI Risk {risk_score}/100 ({risk_level.upper()}): "
            + "; ".join(flags[:3])
            + f". {len(triggered_rules)} trigger rule(s) breached."
        )
    else:
        summary = (
            f"AI Risk {risk_score}/100 (NORMAL): All monitored vitals remain within expected clinical thresholds."
        )

    if not recommendations:
        recommendations.append("Continue routine telemetry monitoring per active care plan.")

    return {
        "risk_score": risk_score,
        "risk_level": risk_level,
        "flags": flags,
        "summary": summary,
        "recommendations": recommendations,
        "triggered_rules": triggered_rules,
    }


def validate_patient_payload(payload: dict[str, Any], partial: bool = False) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    if not partial or "full_name" in payload:
        name = str(payload.get("full_name", "")).strip()
        if len(name) < 2:
            raise ValueError("'full_name' must be at least 2 characters.")
        cleaned["full_name"] = name
    if not partial or "age" in payload:
        cleaned["age"] = safe_int(payload.get("age"), "age", 0, 125)
    if not partial or "gender" in payload:
        cleaned["gender"] = str(payload.get("gender", "Other")).strip() or "Other"
    if not partial or "ward" in payload:
        ward = str(payload.get("ward", "")).strip()
        if not ward:
            raise ValueError("'ward' is required.")
        cleaned["ward"] = ward
    if not partial or "condition" in payload:
        condition = str(payload.get("condition", "")).strip()
        if not condition:
            raise ValueError("'condition' is required.")
        cleaned["condition"] = condition
    if not partial or "assigned_physician" in payload:
        cleaned["assigned_physician"] = str(
            payload.get("assigned_physician", "Dr. Maya Patel")
        ).strip() or "Dr. Maya Patel"
    if not partial or "care_coordinator" in payload:
        cleaned["care_coordinator"] = str(
            payload.get("care_coordinator", "Nurse Liam Ortiz")
        ).strip() or "Nurse Liam Ortiz"
    if "contact_phone" in payload or not partial:
        cleaned["contact_phone"] = str(payload.get("contact_phone", "")).strip()
    if "emergency_contact" in payload or not partial:
        cleaned["emergency_contact"] = str(payload.get("emergency_contact", "")).strip()
    if "status" in payload:
        status = str(payload.get("status", "monitoring")).strip().lower()
        if status not in VALID_PATIENT_STATUSES:
            raise ValueError(f"'status' must be one of {sorted(VALID_PATIENT_STATUSES)}.")
        cleaned["status"] = status
    return cleaned


def validate_vitals_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "heart_rate": safe_int(payload.get("heart_rate"), "heart_rate", 20, 260),
        "spo2": safe_int(payload.get("spo2"), "spo2", 40, 100),
        "bp_systolic": safe_int(payload.get("bp_systolic"), "bp_systolic", 40, 300),
        "bp_diastolic": safe_int(payload.get("bp_diastolic"), "bp_diastolic", 20, 200),
        "temperature": safe_float(payload.get("temperature"), "temperature", 30.0, 44.0),
        "respiratory_rate": safe_int(payload.get("respiratory_rate"), "respiratory_rate", 4, 70),
        "blood_glucose": safe_int(payload.get("blood_glucose"), "blood_glucose", 20, 700),
        "symptoms": str(payload.get("symptoms", "")).strip()[:300],
        "source": str(payload.get("source", "manual")).strip().lower() or "manual",
    }


def validate_rule_payload(payload: dict[str, Any], partial: bool = False) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    if not partial or "name" in payload:
        name = str(payload.get("name", "")).strip()
        if len(name) < 3:
            raise ValueError("'name' must be at least 3 characters.")
        cleaned["name"] = name
    if not partial or "patient_id" in payload:
        cleaned["patient_id"] = str(payload.get("patient_id", "ALL")).strip() or "ALL"
    if not partial or "metric" in payload:
        metric = str(payload.get("metric", "")).strip().lower()
        if metric not in VALID_METRICS:
            raise ValueError(f"'metric' must be one of {sorted(VALID_METRICS)}.")
        cleaned["metric"] = metric
    if not partial or "operator" in payload:
        op = str(payload.get("operator", "")).strip()
        if op not in VALID_OPERATORS:
            raise ValueError(f"'operator' must be one of {sorted(VALID_OPERATORS)}.")
        cleaned["operator"] = op
    if not partial or "threshold" in payload:
        cleaned["threshold"] = safe_float(payload.get("threshold"), "threshold", 0, 1000)
    if not partial or "severity" in payload:
        sev = str(payload.get("severity", "medium")).strip().lower()
        if sev not in VALID_SEVERITIES:
            raise ValueError(f"'severity' must be one of {sorted(VALID_SEVERITIES)}.")
        cleaned["severity"] = sev
    if "notify_channel" in payload or not partial:
        cleaned["notify_channel"] = (
            str(payload.get("notify_channel", "SNS + Care Team")).strip() or "SNS + Care Team"
        )
    if "ai_guidance" in payload or not partial:
        cleaned["ai_guidance"] = str(payload.get("ai_guidance", "")).strip()
    if "active" in payload or not partial:
        cleaned["active"] = bool(payload.get("active", True))
    return cleaned


def process_vital_reading(patient: dict[str, Any], vital_data: dict[str, Any]) -> dict[str, Any]:
    """Store vital reading, run AI engine, update patient record, create alerts & dispatch SNS."""
    rules = store.list_rules()
    ai_result = evaluate_vitals_ai(patient, vital_data, rules)
    recorded_at = iso_now()

    reading = {
        "reading_id": gen_id("VIT"),
        "patient_id": patient["patient_id"],
        "recorded_at": recorded_at,
        **vital_data,
        "ai_risk_score": ai_result["risk_score"],
        "ai_risk_level": ai_result["risk_level"],
        "ai_flags": ai_result["flags"],
        "triggered_rule_ids": [t["rule"]["rule_id"] for t in ai_result["triggered_rules"]],
    }
    store.put_vital(reading)

    # Update patient latest vitals & AI risk status
    patient["latest_vitals"] = {
        "heart_rate": vital_data["heart_rate"],
        "spo2": vital_data["spo2"],
        "bp_systolic": vital_data["bp_systolic"],
        "bp_diastolic": vital_data["bp_diastolic"],
        "temperature": vital_data["temperature"],
        "respiratory_rate": vital_data["respiratory_rate"],
        "blood_glucose": vital_data["blood_glucose"],
        "recorded_at": recorded_at,
        "source": vital_data["source"],
    }
    patient["risk_score"] = ai_result["risk_score"]
    patient["risk_level"] = ai_result["risk_level"]
    patient["ai_summary"] = ai_result["summary"]
    if ai_result["risk_level"] == "critical":
        patient["status"] = "critical"
    elif ai_result["risk_level"] in ("high", "elevated") or ai_result["triggered_rules"]:
        patient["status"] = "monitoring"
    elif patient.get("status") != "discharged":
        patient["status"] = "stable"
    patient["updated_at"] = recorded_at
    store.put_patient(patient)

    created_alerts: list[dict[str, Any]] = []
    dispatched_notifications: list[dict[str, Any]] = []

    for match in ai_result["triggered_rules"]:
        rule = match["rule"]
        alert_id = gen_id("ALT")
        metric_label = METRIC_LABELS.get(match["metric"], (match["metric"], ""))[0]
        subject = (
            f"[{rule['severity'].upper()}] careNexus Alert: "
            f"{patient['full_name']} ({metric_label} {match['observed_formatted']})"
        )
        msg = (
            f"Patient {patient['full_name']} ({patient['patient_id']}, {patient['ward']}) "
            f"triggered rule '{rule['name']}'. Observed {metric_label}: {match['observed_formatted']} "
            f"(threshold {match['threshold_formatted']}). AI Risk Score: {ai_result['risk_score']}/100. "
            f"Recommended action: {rule.get('ai_guidance') or ai_result['recommendations'][0]}"
        )
        notif = store.dispatch_sns_notification(
            subject=subject,
            message=msg,
            severity=rule["severity"],
            alert_id=alert_id,
            patient_id=patient["patient_id"],
            patient_name=patient["full_name"],
        )
        dispatched_notifications.append(notif)

        alert = {
            "alert_id": alert_id,
            "patient_id": patient["patient_id"],
            "patient_name": patient["full_name"],
            "ward": patient["ward"],
            "rule_id": rule["rule_id"],
            "title": rule["name"],
            "description": (
                f"{vital_data['source'].title()} reading recorded {metric_label} at "
                f"{match['observed_formatted']} (threshold {match['threshold_formatted']})."
            ),
            "severity": rule["severity"],
            "status": "open",
            "metric": match["metric"],
            "observed_value": match["observed_formatted"],
            "threshold_value": match["threshold_formatted"],
            "ai_risk_score": ai_result["risk_score"],
            "ai_recommendation": rule.get("ai_guidance") or ai_result["recommendations"][0],
            "assigned_to": patient.get("assigned_physician", "On-Call Team"),
            "acknowledged_by": "",
            "resolution_notes": "",
            "sns_message_id": notif["sns_message_id"],
            "created_at": recorded_at,
            "updated_at": recorded_at,
            "resolved_at": "",
        }
        store.put_alert(alert)
        created_alerts.append(alert)

    return {
        "reading": reading,
        "patient": patient,
        "ai_analysis": {
            "risk_score": ai_result["risk_score"],
            "risk_level": ai_result["risk_level"],
            "flags": ai_result["flags"],
            "summary": ai_result["summary"],
            "recommendations": ai_result["recommendations"],
            "triggered_count": len(created_alerts),
        },
        "alerts_created": created_alerts,
        "notifications_sent": dispatched_notifications,
    }


# ---------------------------------------------------------------------------
# Error Handlers
# ---------------------------------------------------------------------------


@app.errorhandler(404)
def handle_404(exc):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Endpoint or resource not found."}), 404
    return render_template("index.html", active_page="dashboard"), 404


@app.errorhandler(500)
def handle_500(exc):
    logger.exception("Unhandled server error: %s", exc)
    if request.path.startswith("/api/"):
        return jsonify({"error": "Internal server error."}), 500
    return jsonify({"error": "Internal server error."}), 500


# ---------------------------------------------------------------------------
# Frontend Page Routes
# ---------------------------------------------------------------------------


@app.route("/")
def page_dashboard():
    return render_template("index.html", active_page="dashboard")


@app.route("/patients")
def page_patients():
    return render_template("patients.html", active_page="patients")


@app.route("/vitals")
def page_vitals():
    return render_template("vitals.html", active_page="vitals")


@app.route("/alerts")
def page_alerts():
    return render_template("alerts.html", active_page="alerts")


@app.route("/rules")
def page_rules():
    return render_template("rules.html", active_page="rules")


@app.route("/notifications")
def page_notifications():
    return render_template("notifications.html", active_page="notifications")


# ---------------------------------------------------------------------------
# System & Dashboard APIs
# ---------------------------------------------------------------------------


@app.route("/api/health", methods=["GET"])
def api_health():
    return jsonify({"status": "ok", "app": "careNexus", "mode": store.mode, "time": iso_now()})


@app.route("/api/system/status", methods=["GET"])
def api_system_status():
    return jsonify(store.status())


@app.route("/api/system/reset-demo", methods=["POST"])
def api_reset_demo():
    try:
        store.reset_demo_data()
        return jsonify({"message": "Local demo data reset to baseline.", "mode": store.mode})
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 403


@app.route("/api/dashboard/summary", methods=["GET"])
def api_dashboard_summary():
    patients = store.list_patients()
    alerts = store.list_alerts()
    rules = store.list_rules()
    notifications = store.list_notifications()
    vitals = store.list_vitals(limit=50)

    open_alerts = [a for a in alerts if a["status"] != "resolved"]
    critical_open = [a for a in open_alerts if a["severity"] == "critical"]
    resolved_alerts = [a for a in alerts if a["status"] == "resolved"]
    avg_risk = (
        round(sum(float(p.get("risk_score", 0)) for p in patients) / len(patients), 1)
        if patients
        else 0
    )

    severity_breakdown = {sev: 0 for sev in ("critical", "high", "medium", "low")}
    for a in open_alerts:
        sev = a.get("severity", "low")
        if sev in severity_breakdown:
            severity_breakdown[sev] += 1

    status_breakdown = {st: 0 for st in ("open", "acknowledged", "escalated", "resolved")}
    for a in alerts:
        st = a.get("status", "open")
        if st in status_breakdown:
            status_breakdown[st] += 1

    risk_distribution = {"critical": 0, "high": 0, "elevated": 0, "normal": 0}
    for p in patients:
        lvl = p.get("risk_level", "normal")
        if lvl in risk_distribution:
            risk_distribution[lvl] += 1

    return jsonify(
        {
            "kpis": {
                "total_patients": len(patients),
                "critical_patients": sum(1 for p in patients if p.get("status") == "critical"),
                "open_alerts": len(open_alerts),
                "critical_alerts": len(critical_open),
                "resolved_alerts": len(resolved_alerts),
                "active_rules": sum(1 for r in rules if r.get("active", True)),
                "notifications_sent": len(notifications),
                "avg_risk_score": avg_risk,
            },
            "severity_breakdown": severity_breakdown,
            "status_breakdown": status_breakdown,
            "risk_distribution": risk_distribution,
            "priority_alerts": sorted(
                open_alerts,
                key=lambda a: (
                    {"critical": 0, "high": 1, "medium": 2, "low": 3}.get(a["severity"], 9),
                    a.get("created_at", ""),
                ),
            )[:6],
            "high_risk_patients": patients[:5],
            "recent_notifications": notifications[:5],
            "recent_vitals": vitals[:6],
            "system": store.status(),
        }
    )


# ---------------------------------------------------------------------------
# Patients CRUD APIs
# ---------------------------------------------------------------------------


@app.route("/api/patients", methods=["GET"])
def api_list_patients():
    search = request.args.get("search", "").strip().lower()
    status_filter = request.args.get("status", "").strip().lower()
    patients = store.list_patients()
    if search:
        patients = [
            p
            for p in patients
            if search in p["full_name"].lower()
            or search in p["patient_id"].lower()
            or search in p["ward"].lower()
            or search in p["condition"].lower()
        ]
    if status_filter and status_filter != "all":
        patients = [p for p in patients if p.get("status") == status_filter]
    return jsonify({"patients": patients, "count": len(patients)})


@app.route("/api/patients/<patient_id>", methods=["GET"])
def api_get_patient(patient_id: str):
    patient = store.get_patient(patient_id)
    if not patient:
        return jsonify({"error": f"Patient '{patient_id}' not found."}), 404
    patient_vitals = store.list_vitals(patient_id=patient_id, limit=20)
    patient_alerts = [a for a in store.list_alerts() if a["patient_id"] == patient_id]
    return jsonify({"patient": patient, "vitals": patient_vitals, "alerts": patient_alerts})


@app.route("/api/patients", methods=["POST"])
def api_create_patient():
    payload = request.get_json(silent=True) or {}
    try:
        cleaned = validate_patient_payload(payload, partial=False)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    now = iso_now()
    patient = {
        "patient_id": gen_id("PAT"),
        **cleaned,
        "status": cleaned.get("status", "monitoring"),
        "risk_score": 15,
        "risk_level": "normal",
        "latest_vitals": None,
        "ai_summary": "Awaiting initial telemetry or manual vital intake for AI risk scoring.",
        "created_at": now,
        "updated_at": now,
    }
    store.put_patient(patient)
    return jsonify({"patient": patient, "message": "Patient enrolled successfully."}), 201


@app.route("/api/patients/<patient_id>", methods=["PUT"])
def api_update_patient(patient_id: str):
    existing = store.get_patient(patient_id)
    if not existing:
        return jsonify({"error": f"Patient '{patient_id}' not found."}), 404
    payload = request.get_json(silent=True) or {}
    try:
        cleaned = validate_patient_payload(payload, partial=True)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    existing.update(cleaned)
    existing["updated_at"] = iso_now()
    store.put_patient(existing)
    return jsonify({"patient": existing, "message": "Patient profile updated."})


@app.route("/api/patients/<patient_id>", methods=["DELETE"])
def api_delete_patient(patient_id: str):
    if not store.delete_patient(patient_id):
        return jsonify({"error": f"Patient '{patient_id}' not found."}), 404
    return jsonify({"message": f"Patient '{patient_id}' removed."})


# ---------------------------------------------------------------------------
# Vitals Intake & AI Simulation APIs
# ---------------------------------------------------------------------------


@app.route("/api/vitals", methods=["GET"])
def api_list_vitals():
    patient_id = request.args.get("patient_id", "").strip() or None
    limit = min(max(int(request.args.get("limit", 40)), 1), 200)
    vitals = store.list_vitals(patient_id=patient_id, limit=limit)
    patients_map = {p["patient_id"]: p["full_name"] for p in store.list_patients()}
    for v in vitals:
        v["patient_name"] = patients_map.get(v["patient_id"], v["patient_id"])
    return jsonify({"vitals": vitals, "count": len(vitals)})


@app.route("/api/vitals", methods=["POST"])
def api_create_vital():
    payload = request.get_json(silent=True) or {}
    patient_id = str(payload.get("patient_id", "")).strip()
    if not patient_id:
        return jsonify({"error": "'patient_id' is required."}), 400
    patient = store.get_patient(patient_id)
    if not patient:
        return jsonify({"error": f"Patient '{patient_id}' not found."}), 404
    try:
        vital_data = validate_vitals_payload(payload)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    result = process_vital_reading(patient, vital_data)
    return jsonify(result), 201


@app.route("/api/vitals/simulate", methods=["POST"])
def api_simulate_vitals():
    payload = request.get_json(silent=True) or {}
    patient_id = str(payload.get("patient_id", "")).strip()
    scenario = str(payload.get("scenario", "hypoxemia")).strip().lower()

    patients = store.list_patients()
    if not patients:
        return jsonify({"error": "No patients available to simulate."}), 400

    patient = store.get_patient(patient_id) if patient_id else random.choice(patients)
    if not patient:
        return jsonify({"error": f"Patient '{patient_id}' not found."}), 404

    scenarios = {
        "hypoxemia": {
            "heart_rate": random.randint(120, 142),
            "spo2": random.randint(84, 89),
            "bp_systolic": random.randint(135, 158),
            "bp_diastolic": random.randint(84, 98),
            "temperature": round(random.uniform(37.4, 38.9), 1),
            "respiratory_rate": random.randint(25, 32),
            "blood_glucose": random.randint(105, 148),
            "symptoms": "Shortness of breath, oxygen desaturation alert",
        },
        "hypertensive": {
            "heart_rate": random.randint(118, 138),
            "spo2": random.randint(94, 97),
            "bp_systolic": random.randint(182, 206),
            "bp_diastolic": random.randint(104, 120),
            "temperature": round(random.uniform(36.7, 37.3), 1),
            "respiratory_rate": random.randint(18, 23),
            "blood_glucose": random.randint(110, 135),
            "symptoms": "Chest pain, severe headache, palpitations",
        },
        "hypoglycemia": {
            "heart_rate": random.randint(98, 118),
            "spo2": random.randint(96, 99),
            "bp_systolic": random.randint(102, 118),
            "bp_diastolic": random.randint(64, 76),
            "temperature": round(random.uniform(36.4, 36.9), 1),
            "respiratory_rate": random.randint(16, 21),
            "blood_glucose": random.randint(48, 66),
            "symptoms": "Sweating, confusion, lightheadedness",
        },
        "sepsis": {
            "heart_rate": random.randint(124, 144),
            "spo2": random.randint(90, 93),
            "bp_systolic": random.randint(84, 96),
            "bp_diastolic": random.randint(52, 62),
            "temperature": round(random.uniform(38.9, 39.8), 1),
            "respiratory_rate": random.randint(25, 31),
            "blood_glucose": random.randint(155, 225),
            "symptoms": "High fever, chills, confusion",
        },
        "normal": {
            "heart_rate": random.randint(64, 82),
            "spo2": random.randint(97, 100),
            "bp_systolic": random.randint(112, 128),
            "bp_diastolic": random.randint(70, 82),
            "temperature": round(random.uniform(36.4, 37.0), 1),
            "respiratory_rate": random.randint(12, 17),
            "blood_glucose": random.randint(88, 118),
            "symptoms": "No acute symptoms",
        },
    }

    vital_data = scenarios.get(scenario, scenarios["hypoxemia"]).copy()
    vital_data["source"] = "simulated"
    result = process_vital_reading(patient, vital_data)
    result["scenario"] = scenario
    return jsonify(result), 201


# ---------------------------------------------------------------------------
# Alerts CRUD & Lifecycle APIs
# ---------------------------------------------------------------------------


@app.route("/api/alerts", methods=["GET"])
def api_list_alerts():
    status_filter = request.args.get("status", "").strip().lower()
    severity_filter = request.args.get("severity", "").strip().lower()
    search = request.args.get("search", "").strip().lower()
    alerts = store.list_alerts()
    if status_filter and status_filter != "all":
        alerts = [a for a in alerts if a.get("status") == status_filter]
    if severity_filter and severity_filter != "all":
        alerts = [a for a in alerts if a.get("severity") == severity_filter]
    if search:
        alerts = [
            a
            for a in alerts
            if search in a.get("patient_name", "").lower()
            or search in a.get("title", "").lower()
            or search in a.get("alert_id", "").lower()
        ]
    return jsonify({"alerts": alerts, "count": len(alerts)})


@app.route("/api/alerts/<alert_id>", methods=["GET"])
def api_get_alert(alert_id: str):
    alert = store.get_alert(alert_id)
    if not alert:
        return jsonify({"error": f"Alert '{alert_id}' not found."}), 404
    return jsonify({"alert": alert})


@app.route("/api/alerts", methods=["POST"])
def api_create_manual_alert():
    payload = request.get_json(silent=True) or {}
    patient_id = str(payload.get("patient_id", "")).strip()
    patient = store.get_patient(patient_id)
    if not patient:
        return jsonify({"error": "Valid 'patient_id' is required."}), 400
    title = str(payload.get("title", "")).strip()
    if len(title) < 3:
        return jsonify({"error": "'title' must be at least 3 characters."}), 400
    severity = str(payload.get("severity", "high")).strip().lower()
    if severity not in VALID_SEVERITIES:
        return jsonify({"error": f"'severity' must be one of {sorted(VALID_SEVERITIES)}."}), 400
    description = str(payload.get("description", "")).strip() or "Manual care-team trigger alert."

    now = iso_now()
    alert_id = gen_id("ALT")
    notif = store.dispatch_sns_notification(
        subject=f"[{severity.upper()}] careNexus Manual Alert: {patient['full_name']}",
        message=f"Manual alert raised for {patient['full_name']} ({patient['ward']}): {title}. {description}",
        severity=severity,
        alert_id=alert_id,
        patient_id=patient["patient_id"],
        patient_name=patient["full_name"],
    )

    alert = {
        "alert_id": alert_id,
        "patient_id": patient["patient_id"],
        "patient_name": patient["full_name"],
        "ward": patient["ward"],
        "rule_id": "MANUAL",
        "title": title,
        "description": description,
        "severity": severity,
        "status": "open",
        "metric": str(payload.get("metric", "manual")).strip(),
        "observed_value": str(payload.get("observed_value", "Staff Trigger")).strip(),
        "threshold_value": "Manual",
        "ai_risk_score": patient.get("risk_score", 50),
        "ai_recommendation": "Perform bedside assessment and document care response.",
        "assigned_to": patient.get("assigned_physician", "On-Call Team"),
        "acknowledged_by": "",
        "resolution_notes": "",
        "sns_message_id": notif["sns_message_id"],
        "created_at": now,
        "updated_at": now,
        "resolved_at": "",
    }
    store.put_alert(alert)
    return jsonify({"alert": alert, "notification": notif}), 201


@app.route("/api/alerts/<alert_id>/status", methods=["PATCH"])
def api_update_alert_status(alert_id: str):
    alert = store.get_alert(alert_id)
    if not alert:
        return jsonify({"error": f"Alert '{alert_id}' not found."}), 404
    payload = request.get_json(silent=True) or {}
    new_status = str(payload.get("status", "")).strip().lower()
    if new_status not in VALID_ALERT_STATUSES:
        return jsonify({"error": f"'status' must be one of {sorted(VALID_ALERT_STATUSES)}."}), 400

    actor = str(payload.get("actor", "Care Coordinator")).strip() or "Care Coordinator"
    notes = str(payload.get("resolution_notes", "")).strip()
    now = iso_now()

    alert["status"] = new_status
    alert["updated_at"] = now
    if new_status in ("acknowledged", "escalated") and not alert.get("acknowledged_by"):
        alert["acknowledged_by"] = actor
    if notes:
        alert["resolution_notes"] = notes
    if new_status == "resolved":
        alert["resolved_at"] = now
        if not alert.get("acknowledged_by"):
            alert["acknowledged_by"] = actor

    store.put_alert(alert)

    notif = None
    if new_status in ("escalated", "resolved"):
        notif = store.dispatch_sns_notification(
            subject=f"[{new_status.upper()}] careNexus Alert {alert_id}: {alert['patient_name']}",
            message=(
                f"Alert {alert_id} ({alert['title']}) for {alert['patient_name']} was marked "
                f"{new_status.upper()} by {actor}. "
                + (f"Notes: {notes}" if notes else "")
            ),
            severity="high" if new_status == "escalated" else "low",
            alert_id=alert_id,
            patient_id=alert["patient_id"],
            patient_name=alert["patient_name"],
        )

    return jsonify({"alert": alert, "notification": notif, "message": f"Alert marked {new_status}."})


@app.route("/api/alerts/<alert_id>", methods=["DELETE"])
def api_delete_alert(alert_id: str):
    if not store.delete_alert(alert_id):
        return jsonify({"error": f"Alert '{alert_id}' not found."}), 404
    return jsonify({"message": f"Alert '{alert_id}' deleted."})


# ---------------------------------------------------------------------------
# Trigger Rules CRUD APIs
# ---------------------------------------------------------------------------


@app.route("/api/rules", methods=["GET"])
def api_list_rules():
    rules = store.list_rules()
    return jsonify({"rules": rules, "count": len(rules)})


@app.route("/api/rules", methods=["POST"])
def api_create_rule():
    payload = request.get_json(silent=True) or {}
    try:
        cleaned = validate_rule_payload(payload, partial=False)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    now = iso_now()
    rule = {"rule_id": gen_id("RUL"), **cleaned, "created_at": now, "updated_at": now}
    store.put_rule(rule)
    return jsonify({"rule": rule, "message": "Trigger rule created."}), 201


@app.route("/api/rules/<rule_id>", methods=["PUT"])
def api_update_rule(rule_id: str):
    existing = store.get_rule(rule_id)
    if not existing:
        return jsonify({"error": f"Rule '{rule_id}' not found."}), 404
    payload = request.get_json(silent=True) or {}
    try:
        cleaned = validate_rule_payload(payload, partial=True)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    existing.update(cleaned)
    existing["updated_at"] = iso_now()
    store.put_rule(existing)
    return jsonify({"rule": existing, "message": "Trigger rule updated."})


@app.route("/api/rules/<rule_id>", methods=["DELETE"])
def api_delete_rule(rule_id: str):
    if not store.delete_rule(rule_id):
        return jsonify({"error": f"Rule '{rule_id}' not found."}), 404
    return jsonify({"message": f"Rule '{rule_id}' deleted."})


# ---------------------------------------------------------------------------
# SNS Notifications APIs
# ---------------------------------------------------------------------------


@app.route("/api/notifications", methods=["GET"])
def api_list_notifications():
    notifications = store.list_notifications()
    return jsonify({"notifications": notifications, "count": len(notifications), "mode": store.mode})


@app.route("/api/notifications/test", methods=["POST"])
def api_send_test_notification():
    payload = request.get_json(silent=True) or {}
    subject = str(payload.get("subject", "careNexus Test SNS Dispatch")).strip()
    message = str(
        payload.get(
            "message",
            "This is a verification alert from careNexus verifying Amazon SNS / Local Simulation dispatch.",
        )
    ).strip()
    severity = str(payload.get("severity", "medium")).strip().lower()
    if severity not in VALID_SEVERITIES:
        severity = "medium"

    notif = store.dispatch_sns_notification(
        subject=subject,
        message=message,
        severity=severity,
        alert_id="TEST-DISPATCH",
        patient_id="SYSTEM",
        patient_name="System Verification",
    )
    return jsonify({"notification": notif, "message": "Notification dispatched."}), 201


@app.route("/api/notifications/<notification_id>", methods=["DELETE"])
def api_delete_notification(notification_id: str):
    if not store.delete_notification(notification_id):
        return jsonify({"error": f"Notification '{notification_id}' not found."}), 404
    return jsonify({"message": f"Notification '{notification_id}' removed."})


# ---------------------------------------------------------------------------
# AI Clinical Brief API
# ---------------------------------------------------------------------------


@app.route("/api/ai/brief/<patient_id>", methods=["GET"])
def api_ai_brief(patient_id: str):
    patient = store.get_patient(patient_id)
    if not patient:
        return jsonify({"error": f"Patient '{patient_id}' not found."}), 404
    vitals = store.list_vitals(patient_id=patient_id, limit=5)
    alerts = [a for a in store.list_alerts() if a["patient_id"] == patient_id]
    open_alerts = [a for a in alerts if a["status"] != "resolved"]

    return jsonify(
        {
            "patient_id": patient_id,
            "patient_name": patient["full_name"],
            "risk_score": patient.get("risk_score", 0),
            "risk_level": patient.get("risk_level", "normal"),
            "ai_summary": patient.get("ai_summary", ""),
            "open_alert_count": len(open_alerts),
            "recent_readings": vitals,
            "generated_at": iso_now(),
        }
    )


# ---------------------------------------------------------------------------
# Application Entry Point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1").strip()
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "false").strip().lower() in ("1", "true", "yes")
    logger.info("Starting careNexus on http://%s:%s (mode=%s)", host, port, store.mode)
    app.run(host=host, port=port, debug=debug, use_reloader=False)
