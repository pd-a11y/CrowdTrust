from firebase_admin import db       #type: ignore
from firebase_paths_db import DATABASE_TWEETS_PATH, DATABASE_USER_VOTES_PATH, DATABASE_USER_LOGIN_PATH
from firebase_tweet_db import is_url_in_database, update_vote_counts
from configuration import TerminalMessageColour, SystemModule, DataEntryKeys, DataEntryColumns, VoteCategories, print_audit, model_variation
import datetime



# Generate New Tweet Keys based on Firebase Database
def generate_new_user_db_key():
    ref = db.reference(DATABASE_USER_VOTES_PATH)
    all_entries = ref.get()

    current_id = f"{DataEntryKeys.USER_ID.value}_0000"
    if all_entries:
        for key, entry in all_entries.items():
            if key:
                current_id = key
            else:
                return f"{DataEntryKeys.USER_ID.value}_0001"
        prefix = current_id.split("_")[0] + "_" + current_id.split("_")[1]   # "TWEET_ID"
        count_part = current_id[8:]   # "0001"

        return f"{DataEntryKeys.USER_ID.value}_{int(count_part)+1:04d}"
    else:
        return f"{DataEntryKeys.USER_ID.value}_0001"


def get_login_check(username, password):
    ref = db.reference(DATABASE_USER_LOGIN_PATH)
    all_entries = ref.get()
    if all_entries:
        for key, entry in all_entries.items():
            if entry.get(DataEntryColumns.USERNAME.value) == username and entry.get(DataEntryColumns.PASSWORD.value) == password:
                print_audit(f"{SystemModule.USER_LOGIN.value}", f"Login Credentials Correct {username} {password}", TerminalMessageColour.GREEN.value)
                add_user_to_database(username)
                return True
    print_audit(f"{SystemModule.USER_LOGIN.value}", f"Login Credentials Incorrect {username} {password}", TerminalMessageColour.RED.value)
    return False
            

def get_username_from_email(email):
    print_audit(f"{SystemModule.USER_DB.value}", f"Getting Username from Email {email}", TerminalMessageColour.YELLOW.value)
    ref = db.reference(DATABASE_USER_LOGIN_PATH)
    all_entries = ref.get()
    if all_entries:
        for key, entry in all_entries.items():
            if entry.get(DataEntryColumns.EMAIL.value) == email:
                username = entry.get(DataEntryColumns.USERNAME.value)
                print_audit(f"{SystemModule.USER_DB.value}", f"Username {username} Retrieved from Email {email}", TerminalMessageColour.GREEN.value)
                return username
    print_audit(f"{SystemModule.USER_DB.value}", f"Username Not Found from Email {email}", TerminalMessageColour.RED.value)
    return email



def is_user_in_database(username):
    print_audit(f"{SystemModule.USER_DB.value}", f"Checking if User {username} Exist in Database", TerminalMessageColour.YELLOW.value)
    ref = db.reference(DATABASE_USER_VOTES_PATH)
    all_entries = ref.get()
    if all_entries:
        for key, entry in all_entries.items():
            if entry.get(DataEntryColumns.USERNAME.value) == username:
                print_audit(f"{SystemModule.USER_DB.value}", f"Username {username} found with key: {key}", TerminalMessageColour.GREEN.value)
                return True
    print_audit(f"{SystemModule.USER_DB.value}", f"Username {username} Not Found in The Database", TerminalMessageColour.RED.value)
    return False


# Updates Users Firebase Database
def add_user_to_database(username):
    new_user_id = generate_new_user_db_key()
    print_audit(f"{SystemModule.USER_DB.value}", f"Adding New Users to User Database - {username}", TerminalMessageColour.YELLOW.value)
    user_ref = db.reference(DATABASE_USER_VOTES_PATH)
    new_entry = {
        DataEntryColumns.USERNAME.value: username
    }

    if is_user_in_database(username):
        print_audit(f"{SystemModule.USER_DB.value}", f"User {username} Already Exist in QTrust Database", TerminalMessageColour.GREEN.value)
    else:
        # print(f'New User Acquiried: {username}')
        print_audit(f"{SystemModule.USER_DB.value}", f"New User Acquired: {username}", TerminalMessageColour.YELLOW.value)
        if new_user_id:
            user_ref.child(new_user_id).set(new_entry)
            print_audit(f"{SystemModule.USER_DB.value}", f"New User - {username} Is Registered Into QTrust/Users Database",TerminalMessageColour.GREEN.value)
    
    # print(f"{TerminalMessageColour.GREEN.value}User {username} Exists in The User Database{TerminalMessageColour.RESET.value}")
    print_audit(f"{SystemModule.USER_DB.value}", f"User {username} Exists in The User Database",TerminalMessageColour.GREEN.value)




# Updates Votes in User Database (Uncertain --> Real || Fake)
def update_votes(username, url, vote_category):
    print_audit(f"{SystemModule.USER_VOTE.value}", f"Updating Votes in User Database", TerminalMessageColour.YELLOW.value)
    tweet_ref = db.reference(DATABASE_TWEETS_PATH)
    user_ref = db.reference(DATABASE_USER_VOTES_PATH)
    all_tweet_entries = tweet_ref.get()
    all_user_entries = user_ref.get()

    if is_url_in_database(url):
        if all_tweet_entries:
            for user_key, user_entry in all_user_entries.items():
                if user_entry.get(DataEntryColumns.USERNAME.value) == username:
                    for tweet_key, tweet_entry in all_tweet_entries.items():
                        if tweet_entry[DataEntryColumns.URL_LINK.value] == url:

                            # print(f"{TerminalMessageColour.GREEN.value}Found Entry for URL: {url} with key: {tweet_key}{TerminalMessageColour.RESET.value}")
                            print_audit(f"{SystemModule.TWEET_DB.value}", f"Found Entry for URL: {url} with key: {tweet_key}", TerminalMessageColour.GREEN.value)
                            print_audit(f"{SystemModule.TWEET_DB.value}", f"Current Vote Count for URL {url} - {VoteCategories.REAL.value} - {tweet_entry[DataEntryColumns.VOTE_REAL_COUNT.value]} | {VoteCategories.FAKE.value} - {tweet_entry[DataEntryColumns.VOTE_FAKE_COUNT.value]}", TerminalMessageColour.GREEN.value)
                            user_ref.child(user_key).update({tweet_key: vote_category})
                            update_vote_counts(url)

                            # Return True if The Entry is Found
                            return True
    print_audit(f"{SystemModule.USER_VOTE.value}", f"No Entry Found for URL: {url}", TerminalMessageColour.RED.value)
    # Returns False if No Entry was Found
    return False 




# Process True Vote Count Increment on Specified URL Link
def add_real_count(username, url):
    print_audit(f"{SystemModule.USER_VOTE.value}", f"Adding {VoteCategories.REAL.value} Votes",TerminalMessageColour.YELLOW.value)
    if is_user_in_database(username):

        update_votes(username, url, VoteCategories.REAL.value)
        print_audit(f"{SystemModule.USER_VOTE.value}", f"Added {VoteCategories.REAL.value} Votes",TerminalMessageColour.GREEN.value)


# Process True Vote Count Increment on Specified URL Link
def add_fake_count(username, url):
    print_audit(f"{SystemModule.USER_VOTE.value}", f"Adding {VoteCategories.REAL.value} Votes",TerminalMessageColour.YELLOW.value)
    if is_user_in_database(username):

        update_votes(username, url, VoteCategories.FAKE.value)
        print_audit(f"{SystemModule.USER_VOTE.value}", f"Added {VoteCategories.FAKE.value} Votes",TerminalMessageColour.GREEN.value)