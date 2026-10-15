from enum import Enum
from datetime import datetime, timezone, timedelta, time


dev_mode = not True
train_mode = False
audit_barrier = '============================================================================================================================================================'


class VoteCategories(Enum):
    UNCERTAIN = "Uncertain"
    REAL = "Real"
    FAKE = "Fake"

class DataEntryKeys(Enum):
    TWEET_ID = "TWEET_ID"
    USER_ID = "USER_ID"
    BLOCKCHAIN = "BLOCKCHAIN"

class DataEntryColumns(Enum):
    URL_LINK = "url_link"
    AI_INDEX = "ai_index"
    VOTE_REAL_COUNT = "vote_real_count"
    VOTE_FAKE_COUNT = "vote_fake_count"
    EVALUATED_WITH = "evaluated_with"
    INSERTED_AT = "inserted_at"
    SUBMITTED_BY = "submitted_by"
    RECORD_HASH = "record_hash"
    TX_HASH = "tx_hash"
    HEIGHT = "height"
    SYSTEM_VERSION = "system_version"
    USERNAME = "username"
    PASSWORD = "password"
    EMAIL = "email"
    AUTHOR = "author"
    TWEET_TEXT = "tweet_text"
    POST_DATE = "post_date"
    TRUST_INDEX = "trust_index"
    HISTORY = "history"
    LATEST_RECORD_HASH = "latest_record_hash"
    LATEST_TX_HASH = "latest_tx_hash"
    LATEST_HEIGHT = "latest_height"


class TerminalMessageColour(Enum):
    RED = '\033[31m'
    GREEN = '\033[32m'
    YELLOW = '\033[33m'
    BLUE = '\033[34m'
    RESET = '\033[0m'

class SystemModule(Enum):
    MAIN_SYS = "MAIN SYSTEM"
    AI_MODEL = "QUANTUM ML"
    TWEET_DB = "DATABASE TWEET"
    USER_DB = "DATABASE USERS"
    USER_VOTE = "USER VOTES"
    USER_LOGIN = "USER LOGIN"
    TEXT_DATASET = "TEXT DATASET"
    TRUST_INDEX = "TRUST INDEX REPORT"
    SYNTHESIS = "SYNTHESIS"
    TEXT_RECORD = "TEXT RECORD"
    BLOCKCHAIN_DB = "DATABASE BLOCKCHAIN"
    BLOCKCHAIN = "BLOCKCHAIN"
    ENTROPY = "ENTROPY"

class AIModel(Enum):
    QUANTUM_MODEL_4I1O = (1, "quantum_4_input_1_output_model", "Quantum 4 Input 1 Output Model", 4, 1)
    QUANTUM_MODEL_4I4O = (2, "quantum_4_input_4_output_model", "Quantum 4 Input 4 Output Model", 4, 4)
    QUANTUM_MODEL_8I1O = (3, "quantum_8_input_1_output_model", "Quantum 8 Input 1 Output Model", 8, 1)
    QUANTUM_MODEL_8I8O = (4, "quantum_8_input_8_output_model", "Quantum 8 Input 8 Output Model", 8, 8)
    # DONT SELECT 16 INPUT VARIATIONS UNLESS YOU CAN WAIT ONE WHOLE DAY FOR EACH EPOCH FOR THE MODEL TO TRAIN

    def __init__(self, id, filename, layer_name, num_inputs, num_outputs):
        self.id = id
        self.filename = filename
        self.layer_name = layer_name
        self.num_inputs = num_inputs
        self.num_outputs = num_outputs

model_variation = AIModel.QUANTUM_MODEL_4I4O


def print_audit(action, message, color=TerminalMessageColour.RESET.value):
    print(f"({datetime.utcnow().replace(tzinfo=timezone.utc).astimezone(timezone(timedelta(hours=8))).isoformat()}){color}[{action}] {message}{TerminalMessageColour.RESET.value}")