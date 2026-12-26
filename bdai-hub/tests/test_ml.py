"""
tests/test_ml.py -- Checks for the from-scratch ML library.

Run all tests from the bdai-hub folder:
    python3 -m unittest discover -s tests -v

Each test checks a property a correct implementation MUST have (a known
answer, a round trip, an invariant) rather than an exact number that could
change with an innocent refactor.
"""

import math
import unittest

from bdai import ml
from bdai.ml import linalg as la
from bdai.ml import metrics
from bdai.ml.datasets import load, load_iris
from bdai.ml.model_selection import KFold, cross_val_score, train_test_split
from bdai.ml.preprocessing import StandardScaler, OneHotEncoder, PolynomialFeatures
from bdai.ml.text import TfidfVectorizer, ngrams, sentiment_analyzer, tokenize


class LinalgTests(unittest.TestCase):
    def test_matmul_and_transpose(self):
        A = [[1, 2], [3, 4]]
        self.assertEqual(la.matmul(A, la.identity(2)), [[1, 2], [3, 4]])
        self.assertEqual(la.transpose([[1, 2, 3]]), [[1], [2], [3]])

    def test_inverse_round_trip(self):
        A = [[4.0, 7.0, 2.0], [3.0, 6.0, 1.0], [2.0, 5.0, 3.0]]
        product = la.matmul(A, la.inverse(A))
        for i in range(3):
            for j in range(3):
                self.assertAlmostEqual(product[i][j], 1.0 if i == j else 0.0, places=9)

    def test_singular_matrix_raises(self):
        with self.assertRaises(ValueError):
            la.inverse([[1.0, 2.0], [2.0, 4.0]])

    def test_softmax_is_a_distribution_and_stable(self):
        p = la.softmax([1000.0, 1001.0, 1002.0])     # would overflow without max-shift
        self.assertAlmostEqual(sum(p), 1.0)
        self.assertTrue(p[2] > p[1] > p[0])

    def test_top_eigenvector(self):
        values, vectors = la.top_eigenvectors([[2.0, 1.0], [1.0, 2.0]], 2)
        self.assertAlmostEqual(values[0], 3.0, places=6)
        self.assertAlmostEqual(values[1], 1.0, places=6)
        self.assertAlmostEqual(abs(vectors[0][0]), math.sqrt(0.5), places=5)


class MetricTests(unittest.TestCase):
    def test_accuracy_and_confusion(self):
        y, p = ["a", "a", "b", "b"], ["a", "b", "b", "b"]
        self.assertEqual(metrics.accuracy_score(y, p), 0.75)
        cm = metrics.confusion_matrix(y, p, ["a", "b"])
        self.assertEqual(cm, [[1, 1], [0, 2]])

    def test_regression_metrics(self):
        y, p = [1.0, 2.0, 3.0], [1.0, 2.0, 3.0]
        self.assertEqual(metrics.mean_squared_error(y, p), 0.0)
        self.assertEqual(metrics.r2_score(y, p), 1.0)
        self.assertAlmostEqual(metrics.r2_score(y, [2.0, 2.0, 2.0]), 0.0)   # predicting the mean


class PreprocessingTests(unittest.TestCase):
    def test_standard_scaler(self):
        X = [[1.0, 10.0], [2.0, 20.0], [3.0, 30.0]]
        Z = StandardScaler().fit_transform(X)
        for j in range(2):
            col = [row[j] for row in Z]
            self.assertAlmostEqual(sum(col) / 3, 0.0)
            self.assertAlmostEqual(sum(v * v for v in col) / 3, 1.0)

    def test_one_hot(self):
        enc = OneHotEncoder().fit(["red", "blue", "red"])
        out = enc.transform(["red", "blue", "purple"])          # unknown -> all zeros
        self.assertEqual([sum(r) for r in out], [1.0, 1.0, 0.0])
        self.assertNotEqual(out[0], out[1])

    def test_polynomial_features(self):
        out = PolynomialFeatures(degree=2).fit_transform([[2.0, 3.0]])
        self.assertIn(4.0, out[0])   # x1^2
        self.assertIn(6.0, out[0])   # x1*x2
        self.assertIn(9.0, out[0])   # x2^2


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        iris = load_iris()
        cls.split = train_test_split(iris.X, iris.y, test_size=0.3, random_state=0, stratify=True)

    def assert_good_classifier(self, model, minimum=0.85):
        X_tr, X_te, y_tr, y_te = self.split
        model.fit(X_tr, y_tr)
        score = model.score(X_te, y_te)
        self.assertGreaterEqual(score, minimum, f"{type(model).__name__} scored {score:.3f}")
        return model

    def test_classifiers_learn_iris(self):
        for model in (ml.KNNClassifier(k=5), ml.LogisticRegression(epochs=150),
                      ml.GaussianNB(), ml.DecisionTreeClassifier(max_depth=4),
                      ml.RandomForestClassifier(n_estimators=10),
                      ml.MLPClassifier(hidden_layers=(8,), epochs=80)):
            with self.subTest(model=type(model).__name__):
                self.assert_good_classifier(model)

    def test_serialisation_round_trip(self):
        X_tr, X_te, *_ = self.split
        for model in (ml.DecisionTreeClassifier(max_depth=3), ml.LogisticRegression(epochs=150),
                      ml.RandomForestClassifier(n_estimators=5)):
            with self.subTest(model=type(model).__name__):
                self.assert_good_classifier(model, 0.8)
                clone = ml.Estimator.from_dict(model.to_dict())
                self.assertEqual(clone.predict(X_te), model.predict(X_te))

    def test_unfitted_model_complains(self):
        with self.assertRaises(Exception):
            ml.KNNClassifier().predict([[1, 2, 3, 4]])

    def test_linear_regression_recovers_line(self):
        X = [[x / 10] for x in range(50)]
        y = [3 * row[0] + 2 for row in X]
        for model in (ml.LinearRegression(), ml.LinearRegression(method="gd", learning_rate=0.1, epochs=2000)):
            with self.subTest(method=model.method):
                model.fit(X, y)
                self.assertAlmostEqual(model.coef_[0], 3.0, places=2)
                self.assertAlmostEqual(model.intercept_, 2.0, places=2)

    def test_gradient_descent_loss_decreases(self):
        d = load("housing")
        Z = StandardScaler().fit_transform(d.X)
        m = ml.LinearRegression(method="gd", learning_rate=0.05, epochs=100).fit(Z, d.y)
        self.assertLess(m.loss_history_[-1], m.loss_history_[0] / 10)

    def test_tree_feature_importances_sum_to_one(self):
        m = self.assert_good_classifier(ml.DecisionTreeClassifier(max_depth=4))
        self.assertAlmostEqual(sum(m.feature_importances_), 1.0, places=6)

    def test_mlp_beats_linear_on_spiral(self):
        d = load("spiral", n_samples=150)
        lin = ml.LogisticRegression(epochs=100).fit(d.X, d.y).score(d.X, d.y)
        net = ml.MLPClassifier(hidden_layers=(16, 16), epochs=120).fit(d.X, d.y).score(d.X, d.y)
        self.assertGreater(net, lin + 0.2)

    def test_regressors(self):
        d = load("housing")
        X_tr, X_te, y_tr, y_te = train_test_split(d.X, d.y, test_size=0.25, random_state=1)
        sc = StandardScaler().fit(X_tr)
        for model in (ml.KNNRegressor(k=5), ml.DecisionTreeRegressor(max_depth=6),
                      ml.MLPRegressor(hidden_layers=(16,), epochs=100)):
            with self.subTest(model=type(model).__name__):
                model.fit(sc.transform(X_tr), y_tr)
                self.assertGreater(metrics.r2_score(y_te, model.predict(sc.transform(X_te))), 0.8)


class UnsupervisedTests(unittest.TestCase):
    def test_kmeans_finds_blobs(self):
        d = load("blobs", n_samples=150, centers=3, random_state=3)
        km = ml.KMeans(n_clusters=3).fit(d.X)
        self.assertEqual(len(set(km.labels_)), 3)
        self.assertGreater(metrics.silhouette_score(d.X, km.labels_), 0.5)

    def test_kmeans_inertia_never_increases(self):
        km = ml.KMeans(n_clusters=4, n_init=1).fit(load_iris().X)
        self.assertEqual(km.history_, sorted(km.history_, reverse=True))

    def test_pca_variance_ratio(self):
        p = ml.PCA(n_components=2).fit(load_iris().X)
        self.assertAlmostEqual(p.explained_variance_ratio_[0], 0.9246, places=3)
        self.assertGreater(p.explained_variance_ratio_[0], p.explained_variance_ratio_[1])


class SelectionTests(unittest.TestCase):
    def test_split_sizes_and_stratify(self):
        iris = load_iris()
        X_tr, X_te, y_tr, y_te = train_test_split(iris.X, iris.y, test_size=0.2, random_state=0, stratify=True)
        self.assertEqual((len(X_tr), len(X_te)), (120, 30))
        self.assertEqual(sorted(set(y_te)), sorted(set(iris.y)))
        self.assertEqual(max(y_te.count(c) for c in set(y_te)), 10)

    def test_kfold_covers_every_row_once(self):
        seen = []
        for train, test in KFold(5, random_state=0).split(list(range(23))):
            self.assertFalse(set(train) & set(test))
            seen += test
        self.assertEqual(sorted(seen), list(range(23)))

    def test_cross_val_score(self):
        iris = load_iris()
        scores = cross_val_score(ml.KNNClassifier(k=5), iris.X, iris.y, cv=5)
        self.assertEqual(len(scores), 5)
        self.assertGreater(sum(scores) / 5, 0.9)


class TextTests(unittest.TestCase):
    def test_tokenize_and_ngrams(self):
        self.assertEqual(tokenize("The FAST server!"), ["fast", "server"])
        self.assertEqual(ngrams(["not", "good", "at"], 2), ["not good", "good at"])

    def test_tfidf_rows_are_unit_length(self):
        rows = TfidfVectorizer().fit_transform(["fast server", "slow slow server", "fast login"])
        for row in rows:
            self.assertAlmostEqual(math.sqrt(sum(v * v for v in row)), 1.0)

    def test_sentiment(self):
        a = sentiment_analyzer()
        self.assertEqual(a.analyze("I love this, it is excellent and clear")["label"], "positive")
        self.assertEqual(a.analyze("Terrible, broken and slow")["label"], "negative")


class CatalogTests(unittest.TestCase):
    def test_every_algorithm_builds_with_defaults(self):
        for name in ml.ALGORITHMS:
            with self.subTest(algorithm=name):
                self.assertIsInstance(ml.make_model(name, {}), ml.Estimator)

    def test_params_are_clamped(self):
        model = ml.make_model("knn", {"k": 10_000})
        self.assertLessEqual(model.k, 50)


if __name__ == "__main__":
    unittest.main()
