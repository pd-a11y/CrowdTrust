# python3 -m pip install flask flask_cors pandas matplotlib seaborn nltk bs4 requests pennylane tensorflow keras torch scikit-learn
# python3 main.py

# Importing Libraries
from configuration import TerminalMessageColour, VoteCategories, SystemModule, print_audit, train_mode, audit_barrier
from flask import Flask, request, jsonify
from flask_cors import CORS
from firebase_tweet_db import add_url_to_database, is_url_in_database, is_ai_index_zero
from firebase_user_db import add_real_count, add_fake_count, get_login_check, get_username_from_email
from firebase_paths_db import get_user_id_from_username
from scraping import extract_tweet_details, is_tweet_url, is_tweet_available, extract_raw_tweet_oembed
from trust_index import process_trust_index
from quantum_model import train_and_save_quantum_model, load_saved_quantum_model, evaluate_url


app = Flask(__name__)
CORS(app)


@app.route('/send-login', methods=['POST'])
def send_login():
    data = request.json
    username = data.get('user')
    password = data.get('pass')
    print(audit_barrier)
    print_audit(f"{SystemModule.MAIN_SYS.value}", f"START User Login - {get_user_id_from_username(username)}", TerminalMessageColour.BLUE.value)
    print(audit_barrier)

    print_audit(f"{SystemModule.MAIN_SYS.value}", f"Initializing User Login Extension Side Sequences", TerminalMessageColour.YELLOW.value)
    if get_login_check(username, password):
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"User Login Successful", TerminalMessageColour.GREEN.value)
        print(audit_barrier)
        return jsonify({'success': True, 'message': f'Login Successful'})
    else:
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"User Login Unsuccessful", TerminalMessageColour.RED.value)
        print(audit_barrier)
        return jsonify({'success': False, 'message': f'Error - Username or Password Login Credentials Incorrect\nPlease try again.'})
    

# Process Scraped URL Link Received from popup.js File
@app.route('/send-alert', methods=['POST'])
def send_alert():
    data = request.json
    url = data.get('url')
    username = data.get('username')
    print(audit_barrier)
    print_audit(f"{SystemModule.MAIN_SYS.value}", f"START Check Tweet URL Credibility - {get_user_id_from_username(username)}", TerminalMessageColour.BLUE.value)
    print(audit_barrier)

    print_audit(f"{SystemModule.MAIN_SYS.value}", f"Received New Tweet {url} by User {username}", TerminalMessageColour.YELLOW.value)
    if is_tweet_url(url):
        tweet_text, post_date, author = extract_tweet_details(url)
        html = extract_raw_tweet_oembed(url)
        print(audit_barrier)

        print(f'Tweet HTML: {html}')
        print(f'URL Link:   {url}')
        print(f"Author:     {author}")
        print(f"Tweet Text: {tweet_text}")
        print(f"Post Date:  {post_date}")
        print(audit_barrier)

    if not is_tweet_available(url):
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"Tweet Details Missing", TerminalMessageColour.RED.value)
        print(audit_barrier)
        return jsonify({'message': 'Tweet details missing (possibly deleted or unavailable).'})

    elif ((not is_url_in_database(url)) or is_ai_index_zero(url)) and is_tweet_available(url):
        # Sends the Tweet URL Link to the Firebase Database
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"Adding {url} into Firebase Database", TerminalMessageColour.YELLOW.value)
        add_url_to_database(url, username)
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"URL Link {url} Added into Firebase Database", TerminalMessageColour.GREEN.value)
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"Calling Quantum ML Model for Tweet Evaluation on {url}", TerminalMessageColour.YELLOW.value)
        evaluate_url(url)
    
    print_audit(f"{SystemModule.MAIN_SYS.value}", f"Tweet Evaluation Completed", TerminalMessageColour.GREEN.value)
    return process_trust_index(url, username)


# Process True Vote Count Increment from popup.js File
@app.route('/send-real-vote', methods=['POST'])
def send_real_vote():
    data = request.json
    url = data.get('url')
    username = data.get('username')

    print(audit_barrier)
    print_audit(f"{SystemModule.MAIN_SYS.value}", f"START Vote Real on URL - {get_user_id_from_username(username)}", TerminalMessageColour.BLUE.value)
    print(audit_barrier)

    if is_tweet_url(url) and is_url_in_database(url):
        add_real_count(username, url)
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"Crowdsourcing {VoteCategories.REAL.value} Voting Successful", TerminalMessageColour.GREEN.value)
        print(audit_barrier)
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"END Vote Real on URL - {get_user_id_from_username(username)}", TerminalMessageColour.BLUE.value)
        print(audit_barrier)
        return jsonify({'message': f'You successfully voted {VoteCategories.REAL.value} for\n"{extract_tweet_details(url)[0]}"\n\nWritten by "{extract_tweet_details(url)[2]}"'})
    elif not is_url_in_database(url):
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"Crowdsourcing {VoteCategories.REAL.value} Voting Failed", TerminalMessageColour.RED.value)
        print(audit_barrier)
        return jsonify({'message': 'Error - Please Check Tweet Credibility First Before Voting'})
    else:
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"Crowdsourcing {VoteCategories.REAL.value} Voting Failed", TerminalMessageColour.RED.value)
        print(audit_barrier)
        return jsonify({'message': 'Error - Please Try Again'})




# Process Fake Vote Count Increment from popup.js File
@app.route('/send-fake-vote', methods=['POST'])
def send_fake_vote():
    data = request.json
    url = data.get('url')
    username = data.get('username')

    
    print(audit_barrier)
    print_audit(f"{SystemModule.MAIN_SYS.value}", f"Vote Fake on URL - {get_user_id_from_username(username)}", TerminalMessageColour.BLUE.value)
    print(audit_barrier)
    
    if is_tweet_url(url) and is_url_in_database(url):
        add_fake_count(username, url)
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"Crowdsourcing {VoteCategories.FAKE.value} Voting Successful", TerminalMessageColour.GREEN.value)
        print(audit_barrier)
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"END Vote fake on URL - {get_user_id_from_username(username)}", TerminalMessageColour.BLUE.value)
        print(audit_barrier)
        return jsonify({'message': f'You successfully voted {VoteCategories.FAKE.value} for\n"{extract_tweet_details(url)[0]}"\n\nWritten by "{extract_tweet_details(url)[2]}"'})
    elif not is_url_in_database(url):
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"Crowdsourcing {VoteCategories.FAKE.value} Voting Failed", TerminalMessageColour.RED.value)
        print(audit_barrier)
        return jsonify({'message': 'Error - Please Check Tweet Credibility First Before Voting'})
    else:
        print_audit(f"{SystemModule.MAIN_SYS.value}", f"Crowdsourcing {VoteCategories.FAKE.value} Voting Failed", TerminalMessageColour.RED.value)
        print(audit_barrier)
        return jsonify({'message': 'Error - Please Try Again'})


# -----------------------------
# Program Activation
# -----------------------------
if __name__ == '__main__':
    print(audit_barrier)
    print_audit(f"{SystemModule.MAIN_SYS.value}", f"START QTrust Extension System", TerminalMessageColour.BLUE.value)
    print(audit_barrier)

    if (train_mode):
        train_and_save_quantum_model()
    else:
        load_saved_quantum_model()
        app.run(debug=False)

    print(audit_barrier)
    print_audit(f"{SystemModule.MAIN_SYS.value}", f"END QTrust Extension System", TerminalMessageColour.BLUE.value)
    print(audit_barrier)