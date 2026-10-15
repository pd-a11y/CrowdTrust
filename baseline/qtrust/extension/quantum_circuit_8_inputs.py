import pennylane as qml                                                                                    
from pennylane import numpy as np # Still import pennylane numpy for quantum operations                     
import tensorflow as tf                                                                                     
import torch                                                                                                
import matplotlib.pyplot as plt                                                                                


# Quantum Circuit Definition for 8 Qubits Input Quantum Circuit
num_qubits = 8
dev8 = qml.device("default.qubit", wires=num_qubits)

# Ensure the QNode is configured for the TensorFlow interface
# Accept weights as an argument
@qml.qnode(dev8, interface="tf", diff_method="backprop")
def quantum_circuit_8_inputs(inputs, weights, num_outputs=num_qubits):
    
    # Cast inputs to float64 for compatibility with gradient computation
    inputs = tf.cast(tf.math.real(inputs), tf.float64)

    # Define State Preparation with Angle Embedding
    def state_prepare(input, qbits):
        qml.AngleEmbedding(input, wires=range(qbits))

    # Define Quantum Convolutional Circuit between 2 Qubits
    def conv_circuit(b1, b2, params):
        qml.RZ(-np.pi/2, wires=b2)
        qml.CNOT(wires=[b2, b1])
        qml.RZ(params[0], wires=b1)
        qml.RY(params[1], wires=b2)
        qml.CNOT(wires=[b1, b2])
        qml.RY(params[2], wires=b2)
        qml.CNOT(wires=[b2, b1])
        qml.RZ(np.pi/2, wires=b1)

    # Define Quantum Pooling Circuit between 2 Qubits
    def pool_circuit(b1, b2, params):
        qml.RZ(-np.pi/2, wires=b2)
        qml.CNOT(wires=[b2, b1])
        qml.RZ(params[0], wires=b1)
        qml.RY(params[1], wires=b2)
        qml.CNOT(wires=[b1, b2])
        qml.RY(params[2], wires=b2)

    # Slice weights for each 14 operations
    weight_splits = tf.split(weights, num_or_size_splits=14)

    # Apply QCNN Layers
    state_prepare(inputs, num_qubits)
    conv_circuit(0, 1, weight_splits[0])    # Conv on qubits 0 and 1
    conv_circuit(2, 3, weight_splits[1])    # Conv on qubits 2 and 3
    conv_circuit(4, 5, weight_splits[2])    # Conv on qubits 4 and 5
    conv_circuit(6, 7, weight_splits[3])    # Conv on qubits 6 and 7
    qml.Barrier(wires=range(num_qubits))

    pool_circuit(0, 1, weight_splits[4])    # Pool on qubits 0 and 1
    pool_circuit(2, 3, weight_splits[5])    # Pool on qubits 2 and 3
    pool_circuit(4, 5, weight_splits[6])    # Pool on qubits 4 and 5
    pool_circuit(6, 7, weight_splits[7])    # Pool on qubits 6 and 7
    qml.Barrier(wires=range(num_qubits))

    conv_circuit(1, 3, weight_splits[8])    # Conv on qubits 1 and 3
    conv_circuit(5, 7, weight_splits[9])    # Conv on qubits 5 and 7
    qml.Barrier(wires=range(num_qubits))

    pool_circuit(1, 3, weight_splits[10])   # Pool on qubits 1 and 3
    pool_circuit(5, 7, weight_splits[11])   # Pool on qubits 5 and 7
    qml.Barrier(wires=range(num_qubits))

    conv_circuit(3, 7, weight_splits[12])   # Conv on qubits 3 and 7
    qml.Barrier(wires=range(num_qubits))

    pool_circuit(3, 7, weight_splits[13])   # Pool on qubits 3 and 7
    qml.Barrier(wires=range(num_qubits))
    
    # Flexible Outputs: Either just one qubit (Qubit 8) or All 8 Qubits
    if num_outputs == num_qubits:
        # return [qml.expval(qml.PauliZ(i)) for i in range(num_qubits)]
        return [qml.expval(qml.PauliZ(i)) for i in range(num_qubits)]
    else:
        # return [qml.expval(qml.PauliZ(7))]
        return [qml.expval(qml.PauliZ(num_qubits - 1))]
    

def visualize_quantum_circuit_8_inputs(num_outputs=num_qubits):
    # Generate some dummy data for quantum circuit visualization
    dummy_inputs = torch.tensor([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8])
    dummy_weights = torch.tensor([0.5] * 14 * 3)     # 42 Parameters Needed

    fig, ax = qml.draw_mpl(quantum_circuit_8_inputs, style='pennylane')(dummy_inputs, dummy_weights, num_outputs)
    plt.title("Current Quantum Layer 8-Qubit Input Circuit")
    plt.show()