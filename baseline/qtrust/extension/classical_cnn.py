import matplotlib.pyplot as plt
import seaborn as sns
from tensorflow.keras.models import Sequential
from tensorflow.keras.layers import Embedding, LSTM, Dense
from tensorflow.keras import backend as K
from sklearn.metrics import accuracy_score, confusion_matrix

class FakeNewsClassifier:
    def __init__(self, vocab_size=5000, embedding_dim=128, input_length=200, lstm_units=64):
        """Initialize and build the model."""
        self.model = Sequential([
            Embedding(vocab_size, embedding_dim, input_length=input_length),
            LSTM(lstm_units),
            Dense(1, activation='sigmoid')
        ])
        self.model.compile(loss='binary_crossentropy', optimizer='adam', metrics=['accuracy'])

    def train(self, X_train, y_train, X_val, y_val, epochs=5, batch_size=32):
        """Train the model."""
        history = self.model.fit(
            X_train, y_train,
            epochs=epochs,
            batch_size=batch_size,
            validation_data=(X_val, y_val)
        )
        return history

    def evaluate(self, X_test, y_test):
        """Evaluate the model and plot confusion matrix."""
        loss, accuracy = self.model.evaluate(X_test, y_test)
        print(f"\nTest Accuracy: {accuracy:.2f}")

        # Predictions
        y_pred_prob = self.model.predict(X_test)
        y_pred = (y_pred_prob > 0.5).astype("int32")

        # Confusion matrix
        cm = confusion_matrix(y_test, y_pred)
        plt.figure(figsize=(8, 6))
        sns.heatmap(cm, annot=True, fmt='d', cmap='Blues',
                    xticklabels=['Fake', 'Real'], yticklabels=['Fake', 'Real'])
        plt.xlabel('Predicted Label')
        plt.ylabel('Actual Label')
        plt.title(f'Confusion Matrix (Accuracy: {accuracy_score(y_test, y_pred):.2f})')
        plt.show()

        return accuracy, cm


# 🔧 Simple function to train and test
def run_pipeline(X_train, y_train, X_test, y_test):
    classifier = FakeNewsClassifier()
    classifier.train(X_train, y_train, X_test, y_test, epochs=5, batch_size=32)
    classifier.evaluate(X_test, y_test)