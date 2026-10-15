import json
import hashlib
import os
import re
import requests
from configuration import TerminalMessageColour, DataEntryColumns, print_audit, SystemModule, model_variation
from firebase_blockchain_db import get_history_for_record_hash, update_blockchain_history_by_url
from firebase_paths_db import get_user_id_from_username


CHAIN_SERVICE_URL = os.getenv("CHAIN_SERVICE_URL", "http://127.0.0.1:3001").rstrip("/")


def extract_tweet_key(url: str) -> str:
    m = re.search(r"/status/(\d+)", url)
    return m.group(1) if m else url  # fallback to url if pattern not found


def compute_record_hash(record: dict) -> str:
    print_audit(f"{SystemModule.BLOCKCHAIN.value}", f"Computing Record Hash" ,TerminalMessageColour.YELLOW.value)
    canonical_json = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def commit_to_chain(tweet_key: str, trust_index: float, ai_index: float, real_vote_count: int, fake_vote_count: int, record_hash: str, username: str) -> dict:
    print_audit(f"{SystemModule.BLOCKCHAIN.value}", f"Committing Payload to Chain Service" ,TerminalMessageColour.YELLOW.value)
    payload = {
        "tweetKey": tweet_key,
        "trustIndex": float(trust_index),
        "aiIndex": float(ai_index),
        "voteRealCount": int(real_vote_count),
        "voteFakeCount": int(fake_vote_count),
        "performedBy" : f"{username} - {get_user_id_from_username(username)}",
        "recordHash": record_hash
    }
    r = requests.post(f"{CHAIN_SERVICE_URL}/commit", json=payload, timeout=30)
    r.raise_for_status()
    return r.json()



def generate_blockchain_from_tweet_metadata(url, author, tweet_text, post_date, ai_index, real_vote_count, fake_vote_count, trust_index, username):
    print_audit(f"{SystemModule.BLOCKCHAIN.value}", f"Generating Blockchain From Tweet Metadata" ,TerminalMessageColour.YELLOW.value)
    canonical_record = {
        DataEntryColumns.URL_LINK.value: url.strip(),
        DataEntryColumns.AUTHOR.value: (author or "").strip(),
        DataEntryColumns.TWEET_TEXT.value: (tweet_text or "").strip(),
        DataEntryColumns.POST_DATE.value: (post_date or "").strip(),
        DataEntryColumns.AI_INDEX.value: round(float(ai_index), 2),
        DataEntryColumns.VOTE_REAL_COUNT.value: int(real_vote_count),
        DataEntryColumns.VOTE_FAKE_COUNT.value: int(fake_vote_count),
        DataEntryColumns.TRUST_INDEX.value: round(float(trust_index), 2),
        DataEntryColumns.SUBMITTED_BY.value: (username or "").strip(),
        DataEntryColumns.EVALUATED_WITH.value: (model_variation.layer_name).strip(),
        DataEntryColumns.SYSTEM_VERSION.value: "qtrust_v1.2"
    }

    record_hash = compute_record_hash(canonical_record)
    # update_transaction_hash_by_url(url, record_hash)
    print_audit(f"{SystemModule.BLOCKCHAIN.value}", f"Record Hash Computed - {record_hash}" ,TerminalMessageColour.YELLOW.value)

    existing_proof = get_history_for_record_hash(url, record_hash)
    print_audit(f"{SystemModule.BLOCKCHAIN.value}", f"Retrieving Existing Blockchain History" ,TerminalMessageColour.YELLOW.value)

    if existing_proof and existing_proof.get("tx_hash"):
        txHash = existing_proof["tx_hash"]
        height = existing_proof.get("height")
        chain_error = None
    else:
        txHash = None
        height = None
        chain_error = None

        try:
            tweet_key = extract_tweet_key(url)
            commit_res = commit_to_chain(tweet_key, trust_index, ai_index, real_vote_count, fake_vote_count, record_hash, username)
            txHash = commit_res.get("txHash")
            height = commit_res.get("height")

            if txHash and height:
                update_blockchain_history_by_url(url, record_hash, txHash, height)
        except Exception as e:
            chain_error = str(e)
            print_audit(f"{SystemModule.BLOCKCHAIN.value}", f"Blockchain commit failed: {chain_error}",TerminalMessageColour.RED.value)
    
    return txHash, height, record_hash, chain_error