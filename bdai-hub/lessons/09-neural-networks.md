# Neural networks and backpropagation

> Neurons, layers, activations, the forward pass, backpropagation with the chain rule, initialisation, momentum — and how bdai/ml/neural.py maps onto PyTorch.

A neural network is several logistic regressions stacked on top of each other, with a non-linear activation between them, all trained together by gradient descent. Once you understand lesson 7, this lesson needs only one new idea: **backpropagation**.

## 1. A neuron

```text
z = w₁x₁ + w₂x₂ + … + b        (a weighted sum: a linear model)
a = activation(z)              (a non-linear squash)
```

A **layer** is many neurons that read the same inputs: `h = activation(W·x + b)`. A **multi-layer perceptron (MLP)** stacks layers:

```text
input (2) → hidden (12, tanh) → hidden (12, tanh) → output (3, softmax)
```

That is exactly the default network in the **Neural Playground**. The Network panel draws every weight, coloured blue for positive and red for negative, with thickness showing how large it is.

### Why the activation matters

Without one, layers collapse: W₂(W₁x) = (W₂W₁)x is still one linear map, however many layers you stack. The non-linearity lets each layer **bend the space** so that the next layer can separate classes that were tangled together.

| Activation | Formula | Notes |
|---|---|---|
| sigmoid | 1/(1+e⁻ᶻ) | outputs 0–1; gradients vanish when \|z\| is large |
| tanh | (eᶻ−e⁻ᶻ)/(eᶻ+e⁻ᶻ) | outputs −1–1, centred on zero; good for small networks |
| ReLU | max(0, z) | cheap and doesn't saturate for z > 0; the default in deep learning |

```bdai
for z in [-3, -1, 0, 1, 3] {
  print(format("z = {}:  sigmoid {}  tanh {}  relu {}", z, round(sigmoid(z), 3), round(tanh(z), 3), relu(z)))
}
```

## 2. The forward pass

```python
def _forward(self, x):
    act = ACTIVATIONS[self.activation][0]
    activations = [x]
    a = x
    last = len(self.weights_) - 1
    for L, (W, b) in enumerate(zip(self.weights_, self.biases_)):
        z = [la.dot(row, a) + bj for row, bj in zip(W, b)]
        a = self._output(z) if L == last else [act(v) for v in z]
        activations.append(a)
    return activations     # keep every layer's output: backprop needs them
```

## 3. Backpropagation: the chain rule, organised

We need ∂Loss/∂w for *every* weight. Working each one out separately would be hopelessly slow. Backprop gets them all in one backward sweep by reusing shared work.

**Step 1: the output layer.** With softmax + cross-entropy, the error signal (the "delta") is the same simple formula as in lesson 7:

```text
δ_out = p − one_hot(true class)
```

**Step 2: the gradients for a layer's weights** are its delta times the layer's input:

```text
∂L/∂W[j][k] = δ[j] · a_prev[k]        ∂L/∂b[j] = δ[j]
```

**Step 3: pass the delta backwards** through the weights, then through the activation's derivative:

```text
δ_prev[k] = (Σⱼ W[j][k] · δ[j]) · activation′(a_prev[k])
```

Repeat steps 2–3 down to the first layer. In `bdai/ml/neural.py` this is the loop `for L in range(n_layers - 1, -1, -1)`, about 15 lines that you should read slowly at least once.

Derivatives in terms of the **output** a (the stored activations):

- tanh′ = 1 − a²
- sigmoid′ = a(1 − a)
- relu′ = 1 if a > 0 else 0

### Work it through by hand: one neuron

```bdai
# One sigmoid neuron learning OR:  inputs [x1, x2] -> 0/1
let data = [[[0, 0], 0], [[0, 1], 1], [[1, 0], 1], [[1, 1], 1]]
let w = [0.1, -0.1]
let b = 0
let lr = 1.0
for epoch in range(300) {
  for pair in data {
    let x = pair[0]
    let y = pair[1]
    let a = sigmoid(dot(w, x) + b)        # forward
    let delta = a - y                      # dLoss/dz for sigmoid + cross-entropy
    w = [w[0] - lr * delta * x[0], w[1] - lr * delta * x[1]]
    b -= lr * delta
  }
}
for pair in data {
  print(pair[0], "->", round(sigmoid(dot(w, pair[0]) + b), 3), " target", pair[1])
}
```

Change the targets to XOR (`0, 1, 1, 0`). A single neuron **cannot** learn XOR, because XOR is not linearly separable. Add a hidden layer and it can. Check with the library:

```bdai
let xor = dataset("xor", {n_samples: 200})
print("logistic:", pct(cross_validate("logistic", xor, 4).mean))
print("MLP [8]: ", pct(cross_validate("mlp", xor, 4, {hidden_layers: [8], epochs: 150}).mean))
```

## 4. Making training work

### Initialisation

All-zero weights → every neuron computes the same thing and gets the same gradient, so they never become different from each other. Random weights that are too large → the activations saturate and the gradients vanish. The fix is to **scale the random weights by 1/√fan_in** (Xavier, for tanh) or **√(2/fan_in)** (He, for ReLU). See `_init_params`.

### Momentum

Plain SGD zig-zags across narrow valleys. Momentum keeps a running *velocity*:

```python
v = mu * v - lr * grad      # mu = 0.9
w += v
```

Consistent directions build up speed, and noisy back-and-forth directions cancel out. Adam, the default optimiser in deep learning, adds a per-weight adaptive learning rate on top of this idea.

### Regularisation

`l2` (weight decay) is the same as in lesson 7. Deep learning adds **dropout** (randomly switching neurons off during training), **early stopping** (stop when the validation loss starts to rise), and **more data**.

### Reading the loss curve

- It falls smoothly and flattens: healthy.
- It is flat from the start: the learning rate is too small, or the network is too small.
- It explodes to NaN: the learning rate is too large. The library raises *"Training diverged"*.
- Training loss keeps falling while validation loss rises: overfitting.

## 5. Neural Playground experiments

1. *Spiral*, no hidden layers (remove both). The boundary is straight and accuracy is about 35–50%.
2. Add one layer of 4 neurons, then 12, then two layers of 12. Watch the boundary gain curves.
3. Switch the activation to ReLU: the boundary becomes piecewise straight, made of kinks.
4. Set the learning rate to the maximum and see whether training becomes unstable.
5. Press **Replay** to watch the boundary form epoch by epoch. The frames come from the `callback(epoch, loss)` hook in `_train`.

## 6. Regression with an MLP

`MLPRegressor` swaps softmax + cross-entropy for a **linear output + MSE**. It also standardises the targets internally, which keeps the gradients in a sensible range.

```bdai
let homes = dataset("housing") |> shuffle(9) |> split(0.8)
let net = train("mlp_regressor", homes[0], {hidden_layers: [16], epochs: 150, scale: true})
print("MLP R²:", round(evaluate(net, homes[1]).r2, 3))
```

## 7. From here to PyTorch

The same network in PyTorch:

```python
import torch
from torch import nn

model = nn.Sequential(
    nn.Linear(2, 12), nn.Tanh(),
    nn.Linear(12, 12), nn.Tanh(),
    nn.Linear(12, 3),                 # CrossEntropyLoss applies softmax itself
)
opt = torch.optim.SGD(model.parameters(), lr=0.05, momentum=0.9, weight_decay=1e-4)
loss_fn = nn.CrossEntropyLoss()

for epoch in range(150):
    for xb, yb in loader:             # mini-batches
        loss = loss_fn(model(xb), yb) # forward
        opt.zero_grad()
        loss.backward()               # backprop: autograd runs the chain rule for you
        opt.step()                    # the momentum update
```

| bdai/ml/neural.py | PyTorch |
|---|---|
| `_forward` | `model(x)` |
| `_loss_and_delta` | `nn.CrossEntropyLoss` |
| the backward `for L in ...` loop | `loss.backward()` (autograd) |
| the velocity update | `torch.optim.SGD(momentum=0.9)` |
| `_init_params` | `nn.Linear`'s default init |

**Autograd** is the big upgrade: PyTorch records every operation and derives the backward pass automatically, for *any* architecture. Convolutional networks (images), recurrent networks and **transformers** (language) are all different `forward` functions. Training is still: forward → loss → backward → step.

## Exercises

1. Make the hand-written neuron learn AND instead of OR.
2. In the Playground, find the *smallest* network that gets above 95% on spiral.
3. Read `_loss_and_delta` in `MLPRegressor`. Its loss is `err²` and its delta is `2·err`. Derive that delta yourself. What would it become if the loss were `½·err²`, as many textbooks write it?
