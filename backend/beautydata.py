import os
import joblib
import numpy as np
from sklearn.base import clone
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest
from sklearn.metrics import accuracy_score
from sklearn.preprocessing import LabelEncoder

PROCESSED_PATH = os.path.join(os.path.dirname(__file__), "processed_data.pkl")


def clean_data(X, y):
    """Chuẩn hóa nhãn và loại bỏ giá trị lỗi NaN/Inf mà không dùng cleanlab gây méo phân phối."""
    X_arr = np.asarray(X, dtype=float)
    y_arr = np.asarray(y)

    finite_mask = np.all(np.isfinite(X_arr), axis=1) & np.isin(y_arr, [1, 2])
    X_valid = X_arr[finite_mask]
    y_valid = y_arr[finite_mask].astype(int)

    le = LabelEncoder()
    y_encoded = le.fit_transform(y_valid)
    return X_valid, y_encoded, le


def compute_time_decay_weights(n_samples, half_life_ratio=0.35):
    """Tạo trọng số suy giảm theo hàm mũ: mẫu càng mới trọng số càng cao."""
    if n_samples <= 0:
        return np.array([], dtype=float)
    half_life = max(1.0, n_samples * half_life_ratio)
    ages = np.arange(n_samples - 1, -1, -1, dtype=float)
    weights = np.exp(-np.log(2.0) * ages / half_life)
    # Chuẩn hóa để mean = 1 giúp ổn định regularization của các model
    return weights / np.mean(weights)


def _fit_with_sample_weight(estimator, X_train, y_train, sample_weight):
    if sample_weight is None:
        estimator.fit(X_train, y_train)
        return estimator

    try:
        if hasattr(estimator, "steps"):
            last_step_name = estimator.steps[-1][0]
            estimator.fit(X_train, y_train, **{f"{last_step_name}__sample_weight": sample_weight})
        else:
            estimator.fit(X_train, y_train, sample_weight=sample_weight)
    except TypeError as exc:
        if "sample_weight" not in str(exc):
            raise
        estimator.fit(X_train, y_train)
    return estimator


def get_beauty_model(X_clean, y_clean, model=None, half_life_ratio=0.35, return_metrics=False, refit_full=True):
    """Đánh giá trung thực trên 20% cuối, sau đó refit đến sát dữ liệu mới nhất khi chạy live."""
    n = len(X_clean)
    train_end = max(1, int(n * 0.80))

    X_train, y_train = X_clean[:train_end], y_clean[:train_end]
    X_val, y_val = X_clean[train_end:], y_clean[train_end:]

    base_template = (
        HistGradientBoostingClassifier(
            max_depth=4,
            min_samples_leaf=50,
            l2_regularization=1.0,
            max_iter=150,
            learning_rate=0.05,
            random_state=42,
        )
        if model is None
        else model
    )

    clf_eval = clone(base_template)
    weights_train = compute_time_decay_weights(len(X_train), half_life_ratio=half_life_ratio)
    _fit_with_sample_weight(clf_eval, X_train, y_train, weights_train)

    val_acc = 0.0
    if len(X_val):
        y_pred_val = clf_eval.predict(X_val)
        val_acc = float(accuracy_score(y_val, y_pred_val))
        print(f"Chronological recent-holdout accuracy: {val_acc * 100:.2f}%")

    if refit_full and n > train_end:
        clf_final = clone(base_template)
        weights_full = compute_time_decay_weights(n, half_life_ratio=half_life_ratio)
        _fit_with_sample_weight(clf_final, X_clean, y_clean, weights_full)
        X_for_iso = X_clean
    else:
        clf_final = clf_eval
        X_for_iso = X_train

    if return_metrics:
        return clf_final, X_for_iso, val_acc
    return clf_final, X_for_iso


def evaluate_new_data(new_row, model, iso_model, le, threshold=0.53, return_details=False):
    """Kiểm tra inlier và ngưỡng xác suất; trả về nhãn gốc (không đảo nhãn)."""
    if new_row is None:
        return (None, 0.0) if return_details else None

    row = np.asarray(new_row, dtype=float).reshape(1, -1)
    if not np.all(np.isfinite(row)):
        return (None, 0.0) if return_details else None

    is_inlier = iso_model.predict(row)[0] == 1
    probs = model.predict_proba(row)[0]
    max_prob = float(np.max(probs))
    predicted_class_idx = int(np.argmax(probs))
    original_label = int(le.inverse_transform([predicted_class_idx])[0])

    if not is_inlier or max_prob < threshold:
        return (None, max_prob) if return_details else None

    return (original_label, max_prob) if return_details else original_label


def save_clean(data, path=PROCESSED_PATH):
    joblib.dump(data, path)


def load_clean(path=PROCESSED_PATH):
    loaded_data = joblib.load(path)
    return loaded_data["X_clean"], loaded_data["y_clean"], loaded_data["le"]


def load_clean_bundle(path=PROCESSED_PATH):
    loaded_data = joblib.load(path)
    return (
        loaded_data["X_clean"],
        loaded_data["y_clean"],
        loaded_data["le"],
        loaded_data.get("features"),
    )
