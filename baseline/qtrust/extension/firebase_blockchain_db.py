from configuration import DataEntryColumns, TerminalMessageColour, SystemModule, DataEntryKeys, print_audit, audit_barrier
from firebase_tweet_db import is_url_in_database, get_tweet_id_from_url
from firebase_paths_db import DATABASE_TWEETS_PATH, DATABASE_BLOCKCHAIN_PATH
from firebase_admin import db       #type: ignore
from datetime import datetime, timezone, timedelta, time



# Generate New Tweet Keys based on Firebase Database
def generate_new_blockchain_db_key(url):
    ref = db.reference(DATABASE_BLOCKCHAIN_PATH)
    all_entries = ref.get()
    tweet_id = get_tweet_id_from_url(url)
    current_timedate = datetime.utcnow().replace(tzinfo=timezone.utc).astimezone(timezone(timedelta(hours=8))).strftime('%Y%m%d')

    current_id = f"{DataEntryKeys.BLOCKCHAIN.value}_{tweet_id}_{current_timedate}0000"
    if all_entries:
        for key, entry in all_entries.items():
            if key == tweet_id:
                for id, record in entry.get(DataEntryColumns.HISTORY.value, {}).items():
                    if id:
                        current_id = id
                    else:
                        return f"{DataEntryKeys.BLOCKCHAIN.value}_{tweet_id}_{current_timedate}0001"
                # prefix = current_id.split("_")[0] + "_" + current_id.split("_")[1]   # "TWEET_ID"
                date_part = current_id[33:41]   # "20261228"
                count_part = current_id[41:]   # "0001"

                if current_timedate == date_part:
                    return f"{DataEntryKeys.BLOCKCHAIN.value}_{tweet_id}_{current_timedate}{int(count_part)+1:04d}"
                else:
                    return f"{DataEntryKeys.BLOCKCHAIN.value}_{tweet_id}_{current_timedate}0001" 


def get_history_for_record_hash(url, record_hash):
    ref = db.reference(DATABASE_BLOCKCHAIN_PATH)
    all_entries = ref.get() or {}

    for key, entry in all_entries.items():
        if entry.get(DataEntryColumns.URL_LINK.value) == url:
            history = entry.get(DataEntryColumns.HISTORY.value, {}) or {}
            proof = history.get(record_hash)
            if proof:
                return {
                    "key": key,
                    "tx_hash": proof.get(DataEntryColumns.TX_HASH.value, ""),
                    "height": proof.get(DataEntryColumns.HEIGHT.value, "")
                }
            return None

    return None



# Updates AI Index Based on URL Link to the Database
def update_transaction_hash_by_url(url, transaction_hash):
    print_audit(f"{SystemModule.BLOCKCHAIN_DB.value}", f"Updating Transaction Hash on {get_tweet_id_from_url(url)}", TerminalMessageColour.YELLOW.value)
    ref = db.reference(DATABASE_TWEETS_PATH)
    all_entries = ref.get()
    if all_entries:
        for key, entry in all_entries.items():
            if entry[DataEntryColumns.URL_LINK.value] == url:
                # print(f"Found entry for URL: {url} with key: {key}")
                print_audit(f"{SystemModule.BLOCKCHAIN_DB.value}", f"Found Entry for URL {url} with Key: {key}", TerminalMessageColour.GREEN.value)
                # Update the 'ai_index' for this specific entry
                # entry[DataEntryColumns.TRANSACTION_HASH.value] = transaction_hash
                ref.child(key).update({DataEntryColumns.RECORD_HASH.value: transaction_hash})
                print_audit(f"{SystemModule.BLOCKCHAIN_DB.value}", f"Updated {DataEntryColumns.RECORD_HASH.value} for key {key} to {transaction_hash}", TerminalMessageColour.GREEN.value)
                return True  
                # Return True if an update was made
    print_audit(f"{SystemModule.BLOCKCHAIN_DB.value}", f"ERROR - No Entry Found for URL: {url}", TerminalMessageColour.RED.value)
    return False # Return False if no entry was found


def print_history(url):
    print_audit(
        f"{SystemModule.BLOCKCHAIN_DB.value}",
        f"Updated Blockchain History on Tweet URL Link - {url}",
        TerminalMessageColour.YELLOW.value
    )
    ref = db.reference(DATABASE_BLOCKCHAIN_PATH)
    all_entries = ref.get()

    if all_entries:
        tweet_id = get_tweet_id_from_url(url)
        if tweet_id in all_entries:
            entry = all_entries[tweet_id]
            history = entry.get("history", {})

            print_audit(f"{SystemModule.BLOCKCHAIN_DB.value}", f"Listing All Blockchain Entries for {get_tweet_id_from_url(url)}", TerminalMessageColour.YELLOW.value)
            print(audit_barrier)

            # Header
            print(f"{'No.':<4}{'Height':<10}{'Record Hash':<70}{'Transaction Hash':<70}{'Inserted at':<30}")
            print(audit_barrier)

            # Rows
            for idx, (blockchain_id, hashes) in enumerate(history.items(), start=1):
                print(
                    f"{idx:<4}"

                    f"{hashes.get('height', ''):<10}"
                    f"{hashes.get('record_hash', ''):<70}"
                    f"{hashes.get('tx_hash', ''):<70}"
                    f"{hashes.get('inserted_at', ''):<30}"
                )
            print(audit_barrier)
            print_audit(f"{SystemModule.BLOCKCHAIN_DB.value}", f"All Blockchain Entries for {get_tweet_id_from_url(url)} Listed", TerminalMessageColour.GREEN.value)

# Updates Blockchain Proof (Record Hash, Transaction Hash, Block Height) Based on URL Link to the Database
def update_blockchain_history_by_url(url, record_hash, tx_hash, height):
    print_audit(f"{SystemModule.BLOCKCHAIN_DB.value}", f"Updating Blockchain History on {get_tweet_id_from_url(url)}", TerminalMessageColour.YELLOW.value)
    ref = db.reference(DATABASE_BLOCKCHAIN_PATH)
    all_entries = ref.get()
    
    if all_entries:
        for key, entry in all_entries.items():
            if key == get_tweet_id_from_url(url):
                # Save this version under proofs/<record_hash>
                proof_ref = ref.child(key).child(DataEntryColumns.HISTORY.value).child(generate_new_blockchain_db_key(url))
                proof_ref.set({
                    DataEntryColumns.RECORD_HASH.value: record_hash,
                    DataEntryColumns.TX_HASH.value: tx_hash,
                    DataEntryColumns.HEIGHT.value: str(height),
                    DataEntryColumns.INSERTED_AT.value: datetime.utcnow().replace(tzinfo=timezone.utc).astimezone(timezone(timedelta(hours=8))).isoformat()
                })

                # Update latest pointers (easy to read later)
                ref.child(key).update({
                    DataEntryColumns.LATEST_RECORD_HASH.value: record_hash,
                    DataEntryColumns.LATEST_TX_HASH.value: tx_hash,
                    DataEntryColumns.LATEST_HEIGHT.value: str(height),
                })
                print_audit(f"{SystemModule.BLOCKCHAIN_DB.value}", f"Updated Blockchain History for {get_tweet_id_from_url(url)}", TerminalMessageColour.GREEN.value)
                print_history(url)
                return True

    print_audit(f"{SystemModule.BLOCKCHAIN_DB.value}", f"ERROR - No Entry Found for URL: {url}", TerminalMessageColour.RED.value)
    return False