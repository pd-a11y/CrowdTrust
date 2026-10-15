import pandas as pd                                                     # type: ignore
import string
import nltk                                                             # type: ignore
from nltk.corpus import stopwords                                       # type: ignore
from tensorflow.keras.preprocessing.text import Tokenizer               # type: ignore
from tensorflow.keras.preprocessing.sequence import pad_sequences       # type: ignore
from sklearn.model_selection import train_test_split                    # type: ignore
from configuration import print_audit, TerminalMessageColour, SystemModule
import warnings
warnings.filterwarnings('ignore')
nltk.download('stopwords')
nltk.download('wordnet')


stop_words = set(stopwords.words('english'))


def shuffle_dataset(data):
    # Check for Required Columns and Handle Missing Ones
    required_cols = ['text']
    return data.reset_index(drop=True)


def tokenize_and_pad(texts, vocab_size=5000, max_len=150, tokenizer_path="tokenizer.json"):
    """
    Tokenize and pad sequences, and save the fitted tokenizer to a file.

    Args:
        texts (list[str]): List of text samples to tokenize.
        vocab_size (int): Maximum vocabulary size.
        max_len (int): Maximum sequence length for padding.
        tokenizer_path (str): Path to save the tokenizer JSON file.

    Returns:
        X (ndarray): Padded sequences.
        tokenizer (Tokenizer): Fitted Keras tokenizer.
    """
    # Initialize and fit tokenizer
    tokenizer = Tokenizer(num_words=vocab_size)
    tokenizer.fit_on_texts(texts)

    # Convert texts to sequences
    sequences = tokenizer.texts_to_sequences(texts)

    # Pad sequences
    X = pad_sequences(sequences, maxlen=max_len)

    return X, tokenizer


def synth_text(text):
    text = clean_text(text)
    # Ensure text is a list containing a single string for prediction
    if isinstance(text, str):
        text = [text]
    elif not isinstance(text, list):
        raise TypeError("Input text must be a string or a list of strings.")
  

    texts, labels = init_dataset_texts_and_labels()

    tokenizer = Tokenizer(num_words=5000)
    tokenizer.fit_on_texts(texts)
    # print_audit(f"SYNTHESIS", f"Synthesizing Dataset Texts", TerminalMessageColour.BLUE.value)
    sequences = tokenizer.texts_to_sequences(text)
    # print_audit(f"SYNTHESIS", f"Converting Input Text Into Sequences", TerminalMessageColour.BLUE.value)
    # print(sequences)
    return pad_sequences(sequences, maxlen=150), sequences



def clean_text(text):
    # Check if the input is a string before applying string methods
    if isinstance(text, str):
        text = text.lower()
        text = "".join([ch for ch in text if ch not in string.punctuation])
        words = text.split()
        words = [word for word in words if word not in stop_words]
        return " ".join(words)
    else:
        # Handle non-string values (like NaN). Return an empty string.
        return ""


def apply_clean(data):
    data['text'][:1000].apply(clean_text)
    data.loc[:, 'text'] = data['text'].apply(clean_text)
    return data



def init_dataset_texts_and_labels(csv_path="Truth_Seeker_DS_With_TimeStamps.csv"):

    # print_audit(f"{SystemModule.TEXT_DATASET.value}", f"Loading Truth Seeker Dataset", TerminalMessageColour.BLUE.value)
    # Load dataset
    truth_seeker_df = pd.read_csv(csv_path)
    # print("Shape of Dataset: ", truth_seeker_df.shape)
    # print("Column Names: ", truth_seeker_df.columns.tolist())
    # print("Dataset Info:")
    # print(truth_seeker_df.info())

    # print("Missing Values per Column:")
    # print(truth_seeker_df.isnull().sum())

    # Filter relevant features
    # print_audit(f"{SystemModule.TEXT_DATASET.value}", f"Filtering Relevant Features", TerminalMessageColour.BLUE.value)
    truth_seeker_filtered_df = truth_seeker_df[['tweet', 'target', 'timestamp']].copy()
    truth_seeker_filtered_df['target'] = truth_seeker_filtered_df['target'].apply(lambda x: 1 if x else 0)
    truth_seeker_filtered_df = truth_seeker_filtered_df.rename(columns={'target': 'label', 'tweet': 'text'})

    # Apply cleaning (assuming you have a function apply_clean defined)
    truth_seeker_filtered_df = apply_clean(truth_seeker_filtered_df)
    truth_seeker_filtered_df = truth_seeker_filtered_df.dropna()

    # print_audit(f"{SystemModule.TEXT_DATASET.value}", f"Displaying Cleaning Dataset", TerminalMessageColour.BLUE.value)
    # print(truth_seeker_filtered_df)

    # Extract texts and labels
    texts = truth_seeker_filtered_df['text'].values
    labels = truth_seeker_filtered_df['label'].values

    # print_audit(f"{SystemModule.TEXT_DATASET.value}", f"Dataset Loading Completed", TerminalMessageColour.GREEN.value)

    return texts, labels
   

import json

def prepare_model_dataset(vocab_size=5000, max_len=150, test_size=0.2, random_state=42, tokenizer_path="tokenizer.json"):
    """
    Load, clean, preprocess, and split the Truth Seeker dataset.
    
    Returns:
        X_train, X_test, y_train, y_test, tokenizer
    """
    # Load and clean dataset
    texts, labels = init_dataset_texts_and_labels()
    
    # Tokenize and pad
    X, tokenizer = tokenize_and_pad(texts, vocab_size, max_len)
    
    # Save tokenizer to file
    with open(tokenizer_path, "w", encoding="utf-8") as f:
        f.write(tokenizer.to_json())
    
    # Train-test split
    X_train, X_test, y_train, y_test = train_test_split(
        X, labels, test_size=test_size, random_state=random_state
    )
    
    return X_train, X_test, y_train, y_test, tokenizer