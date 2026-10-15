from firebase_admin import db       #type: ignore
from firebase_paths_db import DATABASE_TWEETS_PATH, DATABASE_USER_VOTES_PATH, DATABASE_BLOCKCHAIN_PATH, get_user_id_from_username, get_username_from_user_id
from configuration import TerminalMessageColour, SystemModule, DataEntryColumns, DataEntryKeys, VoteCategories, print_audit, model_variation, audit_barrier
from datetime import datetime, timezone, timedelta, time



# Check if the Inserted TWeet URL Link Exist in the Firebase Database
def is_url_in_database(url):
    print_audit(f"{SystemModule.TWEET_DB.value}", f"Checking if Tweet URL Link Exist in Database" ,TerminalMessageColour.YELLOW.value)
    ref = db.reference(DATABASE_TWEETS_PATH)
    all_entries = ref.get()
    if all_entries:
        for key, entry in all_entries.items():
            if entry[DataEntryColumns.URL_LINK.value] == url:
                print_audit(f"{SystemModule.TWEET_DB.value}", f"URL '{url}' Found with Key: {key}", TerminalMessageColour.GREEN.value)
                return True
    print_audit(f"{SystemModule.TWEET_DB.value}", f"URL '{url}' Not Found in Database", TerminalMessageColour.RED.value)
    return False




def is_ai_index_zero(url):
    print_audit(f"{SystemModule.TWEET_DB.value}", f"Checking if AI Index of URL Link is ZERO", TerminalMessageColour.YELLOW.value)
    ref = db.reference(DATABASE_TWEETS_PATH)
    all_entries = ref.get()
    if all_entries:
        for key, entry in all_entries.items():
            if entry[DataEntryColumns.URL_LINK.value] == url:
                # print(f"URL '{url}' found with key: {key}")
                if entry[DataEntryColumns.AI_INDEX.value] == 0:
                    print_audit(f"{SystemModule.TWEET_DB.value}", f"URL '{url}' has AI Index of 0%", TerminalMessageColour.RED.value)
                    return True
                else:
                    print_audit(f"{SystemModule.TWEET_DB.value}", f"URL '{url}' has AI Index of {entry[DataEntryColumns.AI_INDEX.value]}", TerminalMessageColour.GREEN.value)
                    return False
    print_audit(f"{SystemModule.TWEET_DB.value}", f"URL '{url}' Not Found in the Database", TerminalMessageColour.RED.value)
    return False



# Generate New Tweet Keys based on Firebase Database
def generate_new_tweet_db_key():
    ref = db.reference(DATABASE_TWEETS_PATH)
    all_entries = ref.get()
    current_gmt_8_timedate = datetime.utcnow().replace(tzinfo=timezone.utc).astimezone(timezone(timedelta(hours=8))).strftime('%Y%m%d')

    current_id = f"{DataEntryKeys.TWEET_ID.value}_{current_gmt_8_timedate}0000"
    if all_entries:
        for key, entry in all_entries.items():
            if key:
                current_id = key
            else:
                return f"{DataEntryKeys.TWEET_ID.value}_{current_gmt_8_timedate}0001"
        prefix = current_id.split("_")[0] + "_" + current_id.split("_")[1]   # "TWEET_ID"
        date_part = current_id[9:17]   # "20261228"
        count_part = current_id[17:]   # "0001"

        if current_gmt_8_timedate == date_part:
            return f"{DataEntryKeys.TWEET_ID.value}_{current_gmt_8_timedate}{int(count_part)+1:04d}"
        else:
            return f"{DataEntryKeys.TWEET_ID.value}_{current_gmt_8_timedate}0001"



# Adds Tweet URL Link to Firebase Database
def add_url_to_database(url, username):
    custom_key = generate_new_tweet_db_key()
    user_id = get_user_id_from_username(username)
    # print(f"{TerminalMessageColour.YELLOW.value} === [ Adding New Tweet URL Link to Tweet Database - add_url_to_firebase(url) ] === {TerminalMessageColour.RESET.value}")
    print_audit(f"{SystemModule.TWEET_DB.value}", f"Adding New Tweet URL Link to Tweet Database - {url}",TerminalMessageColour.YELLOW.value)
    current_gmt_8_timestamp = datetime.utcnow().replace(tzinfo=timezone.utc).astimezone(timezone(timedelta(hours=8))).isoformat()

    ref = db.reference(DATABASE_TWEETS_PATH)  # Firebase "collection" equivalent
    new_entry = {
        DataEntryColumns.URL_LINK.value: url,
        DataEntryColumns.AI_INDEX.value: 0,
        DataEntryColumns.VOTE_REAL_COUNT.value: 0,
        DataEntryColumns.VOTE_FAKE_COUNT.value: 0,
        DataEntryColumns.EVALUATED_WITH.value : model_variation.layer_name,
        DataEntryColumns.INSERTED_AT.value : current_gmt_8_timestamp,
        DataEntryColumns.SUBMITTED_BY.value: user_id,
    }

    if is_url_in_database(url):
        print_audit(f"{SystemModule.TWEET_DB.value}", f"URL Link {url} Already Exists in the Database",TerminalMessageColour.GREEN.value)
    else:
        print_audit(f"{SystemModule.TWEET_DB.value}", f"New URL Acquired: {url}",TerminalMessageColour.YELLOW.value)
        if custom_key:
            ref.child(custom_key).set(new_entry)
            add_blockchain_to_database_based_on_url(url)
            print_audit(f"{SystemModule.TWEET_DB.value}", f"New Tweet URL Link - {url} stored under custom key '{custom_key}'", TerminalMessageColour.GREEN.value)

    # Print all entries in the path
    all_entries = ref.get()
    if all_entries:
        print_audit(f"{SystemModule.TWEET_DB.value}", f"Listing All Tweet Entries", TerminalMessageColour.YELLOW.value)
        print(audit_barrier)
        # Header
        print(f"{'No.':<4}{'Key':<25}{'URL Link':<65}{'AI':<8}{'Real':<6}{'Fake':<6}{'Inserted at':<35}{'Submitted by'}")
        print(audit_barrier)

        # Rows
        for idx, (key, entry) in enumerate(all_entries.items(), start=1):
            print(
                f"{idx:<4}"  # numbering column
                f"{key:<25}"
                f"{entry.get(DataEntryColumns.URL_LINK.value, ''):<65}"
                f"{entry.get(DataEntryColumns.AI_INDEX.value, ''):<8}"
                f"{entry.get(DataEntryColumns.VOTE_REAL_COUNT.value, ''):<6}"
                f"{entry.get(DataEntryColumns.VOTE_FAKE_COUNT.value, ''):<6}"
                f"{entry.get(DataEntryColumns.INSERTED_AT.value, ''):<35}"
                f"{entry.get(DataEntryColumns.SUBMITTED_BY.value, '')} - "
                f"{get_username_from_user_id(get_user_id_from_url_link(entry.get(DataEntryColumns.URL_LINK.value, '')))}"
            )
        print(audit_barrier)
        print_audit(f"{SystemModule.TWEET_DB.value}", f"All Tweet Entries Listed", TerminalMessageColour.GREEN.value)     
    else:
        # print(f"{TerminalMessageColour.RED.value}ERROR - No Data Found{TerminalMessageColour.RESET.value}")  
        print_audit(f"{SystemModule.TWEET_DB.value}", f"ERROR - No Data Found",TerminalMessageColour.RED.value)


def add_blockchain_to_database_based_on_url(url):
    ref = db.reference(DATABASE_BLOCKCHAIN_PATH)
    new_entry = {
        DataEntryColumns.HISTORY.value: {},
        DataEntryColumns.LATEST_RECORD_HASH.value: "",
        DataEntryColumns.LATEST_TX_HASH.value: "",
        DataEntryColumns.LATEST_HEIGHT.value: "",
    }
    
    if is_url_in_database(url):
        ref.child(get_tweet_id_from_url(url)).set(new_entry)


def get_tweet_id_from_url(url):
    ref = db.reference(DATABASE_TWEETS_PATH)
    all_entries = ref.get()
    if all_entries:
        for key, entry in all_entries.items():
            if entry[DataEntryColumns.URL_LINK.value] == url:
                return key
    return 'TWEET_ID_NOT_FOUND'


# Retrieve the Numeric Value of AI Index, True Vote Count, Fake Vote Count
def get_tweet_entry_metrics(url):
    ref = db.reference(DATABASE_TWEETS_PATH)
    all_entries = ref.get()

    if all_entries:
        for key, entry in all_entries.items():
            if entry[DataEntryColumns.URL_LINK.value] == url:
                return entry[DataEntryColumns.AI_INDEX.value], entry[DataEntryColumns.VOTE_REAL_COUNT.value], entry[DataEntryColumns.VOTE_FAKE_COUNT.value]
    
    return None, None, None


def print_vote_history(url):
    tweet_id = get_tweet_id_from_url(url)

    print_audit(f"{SystemModule.USER_DB.value}", f"Listing All User Votes on {tweet_id}",TerminalMessageColour.YELLOW.value)

    user_ref = db.reference(DATABASE_USER_VOTES_PATH)
    all_user_entries = user_ref.get()

    if is_url_in_database(url):
        if all_user_entries:
            print(audit_barrier)
            # Header
            print(f"{'No.':<4}{'User ID':<15}{'Username':<20}{'Vote':<6}")
            print(audit_barrier)

            # Rows
            row_idx = 1
            for user_id, user_entry in all_user_entries.items():
                # Only print if this user has a vote for the tweet_id
                if tweet_id in user_entry:
                    username = user_entry.get("username", "")
                    vote = user_entry.get(tweet_id, "")
                    print(
                        f"{row_idx:<4}"
                        f"{user_id:<15}"
                        f"{username:<20}"
                        f"{vote:<6}"
                    )
                    row_idx += 1
            print(audit_barrier)
            print_audit(f"{SystemModule.USER_DB.value}", f"All User Votes for {tweet_id} Listed", TerminalMessageColour.GREEN.value) 



# Updates the Vote Counts for AI-Checked Tweet URL Links stored in Firebase Database based on Votes made by Users in Users Database
def update_vote_counts(url):
    print_audit(f"{SystemModule.TWEET_DB.value}", f"Updating Votes Counts for {url}",TerminalMessageColour.YELLOW.value)
    tweet_ref = db.reference(DATABASE_TWEETS_PATH)
    user_ref = db.reference(DATABASE_USER_VOTES_PATH)
    all_tweet_entries = tweet_ref.get()
    all_user_entries = user_ref.get()

    real_sum = 0
    fake_sum = 0

    if is_url_in_database(url):
        if all_tweet_entries:
            for tweet_key, tweet_entry in all_tweet_entries.items():
                if tweet_entry[DataEntryColumns.URL_LINK.value] == url:
                    for user_key, user_entry in all_user_entries.items():
                        # print(f"Located User {user_entry['username']} with Key {user_key} In Users Database")
                        if user_entry.get(tweet_key) == VoteCategories.REAL.value:
                            real_sum += 1
                        if user_entry.get(tweet_key) == VoteCategories.FAKE.value:
                            fake_sum += 1
                    tweet_ref.child(tweet_key).update({DataEntryColumns.VOTE_REAL_COUNT.value: real_sum, DataEntryColumns.VOTE_FAKE_COUNT.value: fake_sum})
                    print_vote_history(url)
                    print_audit(f"{SystemModule.TWEET_DB.value}", f"Vote Counts for URL Link {url} Have Been Succesfully Updated - {VoteCategories.REAL.value} - {real_sum} | {VoteCategories.FAKE.value} - {fake_sum}",TerminalMessageColour.GREEN.value)
                    return True
    print(f"{SystemModule.TWEET_DB.value}", f"No Entry Found For URL {url}",TerminalMessageColour.RED.value)
    return False



def get_user_id_from_url_link(url):
    ref = db.reference(DATABASE_TWEETS_PATH)
    all_entries = ref.get()

    if all_entries:
        for key, entry in all_entries.items():
            if url == entry.get(DataEntryColumns.URL_LINK.value):
                return entry.get(DataEntryColumns.SUBMITTED_BY.value)
    return "ERROR"


# Updates AI Index Based on URL Link to the Database
def update_ai_index_by_url(url, new_ai_index_value):
    print_audit(f"{SystemModule.TWEET_DB.value}", f"Updating AI Index Based on Tweet URL Link - {url}", TerminalMessageColour.YELLOW.value)
    ref = db.reference(DATABASE_TWEETS_PATH)
    all_entries = ref.get()
    if all_entries:
        for key, entry in all_entries.items():
            if entry[DataEntryColumns.URL_LINK.value] == url:
                # print(f"Found entry for URL: {url} with key: {key}")
                print_audit(f"{SystemModule.TWEET_DB.value}", f"Found Entry for URL {url} with Key: {key}", TerminalMessageColour.GREEN.value)
                # Update the 'ai_index' for this specific entry
                entry[DataEntryColumns.AI_INDEX.value] = new_ai_index_value
                ref.child(key).update({DataEntryColumns.AI_INDEX.value: new_ai_index_value})
                print_audit(f"{SystemModule.TWEET_DB.value}", f"Updated '{DataEntryColumns.AI_INDEX.value}' for {key} '{url}' to {new_ai_index_value}%", TerminalMessageColour.GREEN.value)
                return True  
                # Return True if an update was made
    print_audit(f"{SystemModule.TWEET_DB.value}", f"ERROR - No Entry Found for URL: {url}", TerminalMessageColour.RED.value)
    return False # Return False if no entry was found