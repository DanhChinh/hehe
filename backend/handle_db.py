import os
import time
import requests
import pandas as pd

from progress_features import extract_basic_features, extract_progress_features

# --- CẤU HÌNH ---
API_URL = "http://cyan.io.vn/xg79/sync_api.php"
PKL_FILE = os.path.join(os.path.dirname(__file__), "data.pkl")
ID_COL = "sid"


def handle_progress(progress, isEnd=True, rich=False, feature_columns=None, max_steps=30):
    """Extract features from raw progress JSON/list for realtime prediction or sync."""
    if rich:
        feats = extract_progress_features(progress, max_steps=max_steps)
        if feats is None:
            return None
        if feature_columns:
            return [float(feats.get(col, 0.0)) for col in feature_columns]
        return [float(feats[col]) for col in sorted(feats)]
    return extract_basic_features(progress, is_end=isEnd)


def update_local_db(rich=False, max_steps=30):
    """Đồng bộ toàn bộ dữ liệu từ API về file pickle cục bộ."""
    if os.path.exists(PKL_FILE):
        df_local = pd.read_pickle(PKL_FILE)
    else:
        df_local = pd.DataFrame()

    print("[*] Bắt đầu tiến trình đồng bộ toàn bộ dữ liệu...")

    while True:
        last_id = int(df_local[ID_COL].max()) if not df_local.empty else 0

        try:
            response = requests.get(API_URL, params={"last_id": last_id, "limit": 2000}, timeout=30)

            if response.status_code != 200:
                print(f"[X] Lỗi Server ({response.status_code}). Đang tạm dừng...")
                break

            new_data = response.json()

            if not new_data:
                print("[!] Đã đồng bộ xong! Không còn dữ liệu mới trên Server.")
                break

            df_new = pd.DataFrame(new_data)
            print(f"[*] Đang xử lý đợt SID: {last_id} -> {df_new[ID_COL].max()} ({len(df_new)} dòng)")

            if rich:
                extracted_dicts = df_new["progress"].apply(
                    lambda p: extract_progress_features(p, max_steps=max_steps)
                )
                valid_mask = extracted_dicts.notna()
                df_valid = df_new.loc[valid_mask].copy()
                df_feats = pd.DataFrame(extracted_dicts.loc[valid_mask].tolist(), index=df_valid.index)
            else:
                df_new["extracted"] = df_new["progress"].apply(lambda p: handle_progress(p, isEnd=True))
                df_valid = df_new.dropna(subset=["extracted"]).copy()
                df_feats = (
                    pd.DataFrame(df_valid["extracted"].tolist(), index=df_valid.index)
                    if not df_valid.empty
                    else pd.DataFrame()
                )
                if not df_feats.empty:
                    df_feats.columns = [f"feat_{i}" for i in range(df_feats.shape[1])]

            df_new["target"] = df_new.apply(
                lambda r: 1 if (int(r["d1"]) + int(r["d2"]) + int(r["d3"]) > 10) else 2,
                axis=1,
            )

            if not df_valid.empty:
                df_valid["target"] = df_new.loc[df_valid.index, "target"]
                df_final_chunk = pd.concat([df_valid[[ID_COL, "target"]], df_feats], axis=1)

                df_local = pd.concat([df_local, df_final_chunk], ignore_index=True)
                df_local[ID_COL] = pd.to_numeric(df_local[ID_COL])
                df_local = df_local.drop_duplicates(subset=[ID_COL]).sort_values(ID_COL).reset_index(drop=True)

                feat_cols = [c for c in df_local.columns if c not in [ID_COL, "target"]]
                df_local[feat_cols] = df_local[feat_cols].fillna(0)
                df_local.to_pickle(PKL_FILE)
            else:
                max_sid_in_batch = int(df_new[ID_COL].max())
                dummy_data = {ID_COL: [max_sid_in_batch], "target": [0]}
                if not df_local.empty:
                    for col in df_local.columns:
                        if col not in [ID_COL, "target"]:
                            dummy_data[col] = [0]

                dummy = pd.DataFrame(dummy_data)
                df_local = (
                    pd.concat([df_local, dummy], ignore_index=True)
                    .drop_duplicates(subset=[ID_COL])
                    .sort_values(ID_COL)
                    .reset_index(drop=True)
                )
                df_local.to_pickle(PKL_FILE)

            time.sleep(0.5)

        except requests.exceptions.Timeout:
            print("[X] Timeout! Đang thử lại sau 5 giây...")
            time.sleep(5)
            continue
        except Exception as e:
            print(f"[X] Lỗi không xác định: {e}")
            break

    print(f"[OK] Tổng cộng database hiện có: {len(df_local)} phiên.")


def load_data_from_pickle():
    """Đọc dữ liệu từ file pickle theo thứ tự thời gian sid và loại bỏ dòng dummy."""
    if not os.path.exists(PKL_FILE):
        raise FileNotFoundError(f"Không tìm thấy file dữ liệu tại đường dẫn: {PKL_FILE}")

    df = pd.read_pickle(PKL_FILE)
    if df.empty:
        raise ValueError(f"File {PKL_FILE} tồn tại nhưng không có dữ liệu (rỗng).")

    df = df.sort_values(by=ID_COL).reset_index(drop=True)
    # Loại bỏ các dòng dummy target == 0 nếu có
    df = df[df["target"].isin([1, 2])].reset_index(drop=True)

    feature_cols = [col for col in df.columns if col not in [ID_COL, "target"]]
    print(f"[*] Đang tải dữ liệu huấn luyện với các đặc trưng: {feature_cols}")

    data = df[feature_cols].to_numpy(dtype=float)
    label = df["target"].to_numpy(dtype=int)
    return df, data, label

