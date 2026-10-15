import datetime
import os  # CrowdTrust snapshot: configuration from environment variables
import firebase_admin                                                                   #type: ignore
from firebase_admin import credentials                                                  #type: ignore
from firebase_admin import db      
from configuration import DataEntryColumns                                                     #type: ignore

# === [ Firebase Admin Initialization ] ===
SERVICE_ACCOUNT_PATH = os.environ.get("QTRUST_CREDENTIALS", "")  # CrowdTrust snapshot: was a hard-coded key file name

# Your Firebase Realtime Database URL
DATABASE_URL = os.environ.get("QTRUST_DATABASE_URL", "")  # CrowdTrust snapshot: was hard-coded
DATABASE_TWEETS_PATH = 'qtrust/tweets'
DATABASE_USER_VOTES_PATH = 'qtrust/user_votes'
DATABASE_USER_LOGIN_PATH = 'qtrust/user_login'
DATABASE_BLOCKCHAIN_PATH = 'qtrust/blockchain'

# Initialize the Firebase app (only once)
if not firebase_admin._apps:
    cred = credentials.Certificate(SERVICE_ACCOUNT_PATH)
    firebase_admin.initialize_app(cred, {
        'databaseURL': DATABASE_URL
    })


def get_user_id_from_username(username):
    ref = db.reference(DATABASE_USER_VOTES_PATH)
    all_entries = ref.get()

    if all_entries:
        for key, entry in all_entries.items():
            if entry.get(DataEntryColumns.USERNAME.value) == username:
                return key
    return f"UNREGISTERED_USER_NICKNAME_{username}"

def get_username_from_user_id(user_id):
    ref = db.reference(DATABASE_USER_VOTES_PATH)
    all_entries = ref.get()
    if all_entries:
        for key, entry in all_entries.items():
            if key == user_id:
                return entry.get(DataEntryColumns.USERNAME.value)
    return user_id