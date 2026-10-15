import torch                    # type: ignore
import torch.nn as nn           # type: ignore
import pennylane as qml         # type: ignore
import matplotlib.pyplot as plt # type: ignore

dev = qml.device("default.qubit", wires=4)

def state_prepare(input, qbits):
    """
    Prepares the initial state of the qubits using angle embedding.

    Args:
        input (Tensor): Input tensor containing the angles for the qubits.
        qbits (int): Number of qubits to prepare.
    """
    qml.AngleEmbedding(input, wires=range(qbits))


num_wires = 2
dev = qml.device("default.qubit", wires=num_wires)

@qml.qnode(dev)
def conv_circuit(b1, b2, params):
    """
    Applies a convolution operation to the specified qubits using given parameters.

    Args:
        b1 (int): The first qubit index.
        b2 (int): The second qubit index.
        params (Tensor): A tensor containing three parameters for the RZ and RY gates.
    """
    qml.RZ(-torch.pi / 2, wires=b2)    # Rotation-Z gate on qubit 'b2' by -pi/2
    qml.CNOT([b2, b1])                 # CNOT (Control = 'b2', target = 'b1')
    qml.RZ(params[0], wires=b1)        # Rotation-Z on 'b1' with angle params[0]
    qml.RY(params[1], wires=b2)        # Rotation-Y on 'b2' with angle params[1]
    qml.CNOT([b1, b2])                 # CNOT (Control = 'b1', target = 'b2')
    qml.RY(params[2], wires=b2)        # Rotation-Y on 'b2' with angle params[2]
    qml.CNOT([b2, b1])                 # CNOT (Control = 'b2', target = 'b1')
    qml.RZ(torch.pi / 2, wires=b1)     # Rotation-Z on 'b1' by +pi/2



@qml.qnode(dev)
def pool_circuit(b1, b2, params):
    """
    Applies a pooling operation to the specified qubits using given parameters.

    Args:
        b1 (int): The first qubit index.
        b2 (int): The second qubit index.
        params (Tensor): A tensor containing three parameters for the RZ and RY gates.
    """
    qml.RZ(-torch.pi / 2, wires=b2)
    qml.CNOT([b2, b1])
    qml.RZ(params[0], wires=b1)
    qml.RY(params[1], wires=b2)
    qml.CNOT([b1, b2])
    qml.RY(params[2], wires=b2)




def show_qauntum_angle_embedding():
    fig, ax = qml.draw_mpl(state_prepare)([0, 1, 2, 3] , 4)
    plt.title("Quantum AngleEmbedding Circuit")
    plt.show()

def show_quantum_conv_circuit():
    fig, ax = qml.draw_mpl(conv_circuit)(0, 1, [0, 1, 2])
    plt.title("Quantum Convolutional Circuit")
    plt.show()

def show_quantum_pool_circuit():
    fig, ax = qml.draw_mpl(pool_circuit)(0, 1, [0, 1, 2])
    plt.title("Quantum Pooling Circuit")
    plt.show()