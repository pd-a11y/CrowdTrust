"""The four-qubit QTrust layer without baseline UI or plotting imports."""

import math

import pennylane as qml
import tensorflow as tf
from tensorflow.keras.layers import Layer

_NUM_QUBITS = 4
_DEVICE = qml.device("default.qubit", wires=_NUM_QUBITS)


@qml.qnode(_DEVICE, interface="tf", diff_method="backprop")
def quantum_circuit_4_inputs(inputs, weights):
    """Run QTrust's four-qubit circuit for one input or a batch of inputs."""
    inputs = tf.cast(tf.math.real(inputs), tf.float64)
    weight_splits = tf.split(weights, num_or_size_splits=6)

    qml.AngleEmbedding(inputs, wires=range(_NUM_QUBITS))

    def conv(b1, b2, params):
        qml.RZ(-math.pi / 2, wires=b2)
        qml.CNOT(wires=[b2, b1])
        qml.RZ(params[0], wires=b1)
        qml.RY(params[1], wires=b2)
        qml.CNOT(wires=[b1, b2])
        qml.RY(params[2], wires=b2)
        qml.CNOT(wires=[b2, b1])
        qml.RZ(math.pi / 2, wires=b1)

    def pool(b1, b2, params):
        qml.RZ(-math.pi / 2, wires=b2)
        qml.CNOT(wires=[b2, b1])
        qml.RZ(params[0], wires=b1)
        qml.RY(params[1], wires=b2)
        qml.CNOT(wires=[b1, b2])
        qml.RY(params[2], wires=b2)

    conv(0, 1, weight_splits[0])
    conv(2, 3, weight_splits[1])
    pool(0, 1, weight_splits[2])
    pool(2, 3, weight_splits[3])
    conv(1, 3, weight_splits[4])
    pool(1, 3, weight_splits[5])

    return [qml.expval(qml.PauliZ(i)) for i in range(_NUM_QUBITS)]


class QuantumLayer(Layer):
    """Four-input, four-output QTrust quantum layer with 18 trainable weights."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.kernel = self.add_weight(
            name="quantum_weights",
            shape=(18,),
            initializer="uniform",
            trainable=True,
            dtype=tf.float64,
        )

    def call(self, inputs):
        outputs = quantum_circuit_4_inputs(
            tf.cast(inputs, dtype=tf.float64),
            self.kernel,
        )
        outputs = tf.stack(
            [tf.math.real(value) for value in outputs],
            axis=-1,
        )
        return tf.cast(outputs, dtype=tf.float32)

    def compute_output_shape(self, input_shape):
        return (input_shape[0], 4)
