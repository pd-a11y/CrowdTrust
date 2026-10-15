from sklearn.metrics import confusion_matrix, classification_report, accuracy_score, precision_score, recall_score # type: ignore
import matplotlib.pyplot as plt                                         # type: ignore
import seaborn as sns                                                   # type: ignore
from configuration import model_variation

def visualize_training(model):
    """Visualize training history including accuracy and loss curves"""
    plt.figure(figsize=(12, 5))

    # Plot training & validation accuracy values
    plt.subplot(1, 2, 1)
    plt.plot(model.history['class_pred_accuracy'])
    plt.plot(model.history['val_class_pred_accuracy'])
    plt.title(f'Model Accuracy - {model_variation.layer_name}')
    plt.ylabel('Accuracy')
    plt.xlabel('Epoch')
    plt.legend(['Train', 'Validation'], loc='upper left')

    # Plot training & validation loss values
    plt.subplot(1, 2, 2)
    plt.plot(model.history['loss'])
    plt.plot(model.history['val_loss'])
    plt.title(f'Model Loss - {model_variation.layer_name}')
    plt.ylabel('Loss')
    plt.xlabel('Epoch')
    plt.legend(['Train', 'Validation'], loc='upper left')

    plt.tight_layout()
    plt.show()
def evaluate_model(model, X_test, y_test):
    """Evaluate model performance and generate visualizations"""
    # Generate predictions - get only the classification output (first output)
    y_pred = model.predict(X_test)[0]  # [0] selects the 'class_pred' output
    y_pred_class = (y_pred > 0.5).astype('int32')

    # Accuracy
    accuracy = accuracy_score(y_test, y_pred_class)
    print(f"\nAccuracy: {accuracy * 100:.2f}%")

    # Precision
    precision = precision_score(y_test, y_pred_class)
    print(f"Precision: {precision * 100:.2f}%")

    # Recall
    recall = recall_score(y_test, y_pred_class)
    print(f"Recall: {recall * 100:.2f}%")

    # Confusion Matrix
    cm = confusion_matrix(y_test, y_pred_class)
    plt.figure(figsize=(6, 6))
    sns.heatmap(cm, annot=True, fmt='d', cmap='Blues',
                xticklabels=['Negative', 'Positive'],
                yticklabels=['Negative', 'Positive'])
    plt.title(f'Confusion Matrix - {model_variation.layer_name}\nAccuracy: {accuracy * 100:.2f}%\nPrecision: {precision * 100:.2f}%\nRecall: {recall * 100:.2f}%')
    plt.ylabel('True Label')
    plt.xlabel('Predicted Label')
    plt.show()


    # Prediction Distribution
    plt.figure(figsize=(8, 5))
    sns.histplot(y_pred, bins=20, kde=True)
    plt.title('Prediction Probability Distribution')
    plt.xlabel('Predicted Probability')
    plt.ylabel('Count')
    plt.axvline(0.5, color='r', linestyle='--')
    plt.show()



def visualize_quantum_weights(model):
    """Visualize the learned quantum weights"""
    quantum_layer = model.get_layer('quantum_layer_output')
    weights = quantum_layer.get_weights()[0]

    plt.figure(figsize=(12, 6))
    plt.bar(range(len(weights)), weights)
    plt.title('Quantum Layer Weights Distribution')
    plt.xlabel('Weight Index')
    plt.ylabel('Value')
    plt.xticks(range(len(weights)))
    plt.grid(True, linestyle='--', alpha=0.6)
    plt.show()

def plot_quantum_circuit_performance(model):
    """Specialized plot for quantum circuit performance"""
    quantum_acc = model.history.get('quantum_layer_accuracy', None)
    if quantum_acc:
        plt.figure(figsize=(8, 5))
        plt.plot(quantum_acc, label='Quantum Layer Accuracy')
        plt.plot(model.history['val_quantum_layer_accuracy'], label='Validation Quantum Accuracy')
        plt.title('Quantum Layer Performance')
        plt.ylabel('Accuracy')
        plt.xlabel('Epoch')
        plt.legend()
        plt.show()