# Unsupervised learning: clustering and PCA

> Finding structure without labels: k-means with k-means++ initialisation, choosing k with the elbow and silhouette, and PCA via eigenvectors of the covariance matrix.

Most real data has **no labels**: customer logs, sensor readings, documents. Unsupervised learning answers questions like "which groups exist here?" and "what are the main directions of variation?"

## 1. k-means clustering

The goal: split n points into **k groups** so that every point is close to its group's centre (centroid).

```text
1. Choose k starting centres.
2. ASSIGN: every point joins its nearest centre.
3. UPDATE: each centre moves to the mean of its points.
4. Repeat 2–3 until nothing moves.
```

It minimises **inertia**, the sum of squared distances from points to their centre. Each step can only lower the inertia, so it always converges. It may converge to a *local* minimum, though.

Write it yourself on 1-D data:

```bdai
fn mean_or_zero(g) {
  if len(g) == 0 { return 0 }
  return mean(g)
}
let xs = [1, 2, 3, 10, 11, 12, 25, 26, 27]
let centres = [1, 2, 3]                  # a deliberately bad start
for step in range(6) {
  # assign
  let groups = [[], [], []]
  for x in xs {
    let d = map(centres, fn(c) => abs(x - c))
    push(groups[index_of(d, min(d))], x)
  }
  # update
  centres = map(groups, mean_or_zero)
  print("step", step, "centres:", map(centres, fn(c) => round(c, 2)))
}
```

The library version, `KMeans` in `bdai/ml/unsupervised.py`, handles any number of dimensions and adds two important fixes.

### k-means++ initialisation

Random starting centres can land in the same blob. **k-means++** picks the first centre at random. Each following centre is picked with probability **proportional to its squared distance** from the nearest centre already chosen, so the centres start spread out.

### Several restarts

`n_init=4` runs the whole algorithm 4 times from different starts and keeps the run with the lowest inertia.

```bdai
let blobs = dataset("blobs", {n_samples: 240, centers: 4})
let km = kmeans(blobs, 4)
print("inertia:", round(km.inertia, 1), "  silhouette:", round(km.silhouette, 3))
chart("scatter", blobs, {title: "k-means, k = 4", color: km.labels})
```

## 2. Choosing k

### The elbow method

Inertia **always** falls as k grows: with k = n it reaches 0. Plot it and look for the "elbow", where adding clusters stops helping much.

```bdai
let iris = dataset("iris")
let curve = map(range(1, 9), fn(k) => kmeans(iris, k).inertia)
chart("line", curve, {title: "Elbow: inertia for k = 1..8"})
```

### Silhouette score

For each point:

- **a** = its average distance to the other points in its own cluster
- **b** = its average distance to the points in the *nearest other* cluster
- **s = (b − a) / max(a, b)**, which ranges from −1 to 1. Near 1 means it fits its cluster well, near 0 means it is on a border, and below 0 means it is probably in the wrong cluster.

The overall score is the mean of s. Unlike inertia, it can choose k directly: pick the k with the **highest** silhouette.

```bdai
let data = dataset("blobs", {n_samples: 200, centers: 3})
for k in range(2, 7) {
  print("k =", k, " silhouette =", round(kmeans(data, k).silhouette, 3))
}
```

**Cluster Lab** draws both the elbow curve and the inertia per iteration.

### Where k-means fails

k-means assumes **round, similarly sized** clusters, because it uses distance to a centre. On *moons* or *circles* it cuts straight across the shapes. Try it in Cluster Lab. Other algorithms handle those shapes:

- **DBSCAN**: grows clusters through dense regions and also finds outliers.
- **Agglomerative clustering**: repeatedly merges the closest pair of groups.
- **Gaussian mixtures**: "soft" k-means with elliptical clusters and probabilities.

## 3. PCA: Principal Component Analysis

Iris has 4 features, and screens have 2 dimensions. How did ML Lab plot it? **PCA** finds new axes, the *principal components*, that capture as much of the variance as possible:

- **PC1**: the direction along which the data is most spread out.
- **PC2**: the most spread-out direction that is *perpendicular* to PC1.
- …and so on.

```bdai
let flat = pca(dataset("iris"), 2)
chart("scatter", flat, {title: "Iris projected onto PC1 and PC2"})
```

The printout shows PC1 ≈ 92.5% and PC2 ≈ 5.3% of the variance (these match scikit-learn). So 4-D Iris is *almost* 2-D, and a 2-D picture shows nearly everything.

### How it works

1. **Centre** the data (subtract each feature's mean).
2. Compute the **covariance matrix** C (d × d): how much each pair of features varies together.
3. Find the **eigenvectors** of C, the directions that C only stretches without rotating. The eigenvalue is how much variance lies along that direction.
4. Sort them by eigenvalue and keep the top k.
5. **Project**: z = (x − mean) · components.

`bdai/ml/linalg.py` finds eigenvectors with **power iteration**: multiply a random vector by C again and again, normalising each time, and it lines up with the top eigenvector. Then **deflation** removes that component (C ← C − λvvᵀ) and the process repeats for the next one.

```bdai
# Power iteration on a 2x2 matrix, by hand
let C = [[2, 1], [1, 2]]
let v = [1, 0]
for i in range(30) {
  let w = [dot(C[0], v), dot(C[1], v)]
  let norm = sqrt(dot(w, w))
  v = [w[0] / norm, w[1] / norm]
}
print("top eigenvector ≈", map(v, fn(x) => round(x, 4)), "  (exact: [0.7071, 0.7071])")
print("eigenvalue ≈", round(dot(v, [dot(C[0], v), dot(C[1], v)]), 4), "  (exact: 3)")
```

### What PCA is used for

- **Visualisation** of high-dimensional data.
- **Compression and denoising:** keep the components that explain 95% of the variance.
- **Speeding up** other models and reducing collinearity.
- PCA is *linear*. **t-SNE** and **UMAP** are non-linear alternatives that are popular for visualising embeddings.

**Scale first.** If one feature is in metres and another in millimetres, the second one dominates the variance. Cluster Lab's "Standardise features first" checkbox exists for exactly this reason.

## 4. In scikit-learn

```python run
from sklearn.datasets import load_iris
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import silhouette_score

X = load_iris().data              # 150 flowers; the species are not given

km = KMeans(n_clusters=3, n_init=10, random_state=0).fit(X)
print(km.inertia_, silhouette_score(X, km.labels_))

pca = PCA(n_components=2).fit(X)
print(pca.explained_variance_ratio_)
Z = pca.transform(X)
print(Z[:3].round(2))             # the first three flowers, in 2 dimensions
```

(In practice scikit-learn computes PCA with the SVD, not power iteration. The SVD is more numerically stable and gives the same answer.)

## Exercises

1. In Cluster Lab, set *blobs* to 5 centres and find k with the silhouette score. Does it agree with the elbow?
2. Run k-means on *iris* with k = 3 and compare with the true species ("Match with labels"). Which two species get mixed up?
3. Change the power-iteration snippet to use `C = [[4, 1], [2, 3]]`. What eigenvalue do you get? (Check: 5.)
