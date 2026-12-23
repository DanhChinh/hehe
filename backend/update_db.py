from beautydata import clean_data, save_clean
from handle_db import load_data_from_pickle, update_local_db


if __name__ == "__main__":
    update_local_db()
    df, data, label = load_data_from_pickle()

    X_clean, y_clean, le = clean_data(data, label)
    feature_cols = [col for col in df.columns if col not in ("sid", "target")]
    save_clean({"X_clean": X_clean, "y_clean": y_clean, "le": le, "features": feature_cols})
