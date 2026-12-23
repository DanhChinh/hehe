from threading import Lock
from collections import deque
import os
import numpy as np
from sklearn.ensemble import (
    AdaBoostClassifier,
    ExtraTreesClassifier,
    GradientBoostingClassifier,
    HistGradientBoostingClassifier,
    IsolationForest,
    RandomForestClassifier,
)
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from beautydata import (
    PROCESSED_PATH,
    clean_data,
    compute_time_decay_weights,
    evaluate_new_data,
    get_beauty_model,
    load_clean_bundle,
    save_clean,
)
from handle_db import load_data_from_pickle


class AutoPlayPolicy:
    """Chính sách AutoPlay dựa trên kỳ vọng dương sau phí, đồng thuận ensemble và circuit breaker."""

    def __init__(
        self,
        win_payout=0.97,
        min_confidence=0.53,
        min_edge=0.02,
        min_agreement=0.60,
        ewma_alpha=0.15,
        min_ewma_win_rate=0.44,
        min_rounds_for_breaker=15,
        cooldown_rounds=10,
    ):
        self.win_payout = win_payout
        self.min_confidence = min_confidence
        self.min_edge = min_edge
        self.min_agreement = min_agreement
        self.ewma_alpha = ewma_alpha
        self.min_ewma_win_rate = min_ewma_win_rate
        self.min_rounds_for_breaker = min_rounds_for_breaker
        self.cooldown_rounds = cooldown_rounds

        self.active = False
        self.ewma_win_rate = 0.50
        self.observed_count = 0
        self.circuit_broken = False
        self.cooldown_remaining = 0

    def reset_session(self):
        self.active = False
        self.ewma_win_rate = 0.50
        self.observed_count = 0
        self.circuit_broken = False
        self.cooldown_remaining = 0

    def expected_edge(self, confidence):
        """Tính kỳ vọng lợi nhuận trên mỗi đơn vị cược sau phí sàn."""
        p = float(confidence)
        return p * self.win_payout - (1.0 - p)

    def decide(self, history, confidence=0.0, ensemble_agreement=1.0, has_valid_prediction=True):
        if not has_valid_prediction or self.circuit_broken:
            self.active = False
            return False, 0.0

        edge = self.expected_edge(confidence)
        passes_prob = confidence >= self.min_confidence and edge >= self.min_edge
        passes_agreement = ensemble_agreement >= self.min_agreement

        self.active = bool(passes_prob and passes_agreement)
        return self.active, float(edge)

    def observe(self, features, outcome):
        """Cập nhật EWMA win-rate và kích hoạt circuit breaker khi mô hình trượt phân phối."""
        if outcome not in (-1, 1):
            return

        is_win = 1.0 if outcome == 1 else 0.0
        if self.observed_count == 0:
            self.ewma_win_rate = is_win
        else:
            self.ewma_win_rate = self.ewma_alpha * is_win + (1.0 - self.ewma_alpha) * self.ewma_win_rate
        self.observed_count += 1

        if self.circuit_broken:
            self.cooldown_remaining -= 1
            if self.cooldown_remaining <= 0:
                self.circuit_broken = False
                self.ewma_win_rate = 0.50
                self.observed_count = 0
            return

        if self.observed_count >= self.min_rounds_for_breaker and self.ewma_win_rate < self.min_ewma_win_rate:
            self.circuit_broken = True
            self.cooldown_remaining = self.cooldown_rounds
            self.active = False


class MoneyManager:
    """Quản lý vốn theo Fractional Kelly và giới hạn drawdown tối đa."""

    def __init__(
        self,
        initial_gold=100.0,
        win_payout=0.97,
        kelly_fraction=0.25,
        max_bet_fraction=0.05,
        max_drawdown_pct=0.25,
    ):
        self.gold = float(initial_gold)
        self.peak_gold = float(initial_gold)
        self.win_payout = float(win_payout)
        self.kelly_fraction = float(kelly_fraction)
        self.max_bet_fraction = float(max_bet_fraction)
        self.max_drawdown_pct = float(max_drawdown_pct)

        self.bet = 0.0
        self.history = [float(initial_gold)]
        self.isPlayPrev = False
        self.drawdown_locked = False

    def drawdown_pct(self):
        if self.peak_gold <= 0:
            return 0.0
        return max(0.0, (self.peak_gold - self.gold) / self.peak_gold)

    def calc_kelly_fraction(self, confidence):
        p = float(confidence)
        if p <= 0.0:
            return 0.0
        full_kelly = (self.win_payout * p - (1.0 - p)) / self.win_payout
        if full_kelly <= 0.0:
            return 0.0
        return min(self.max_bet_fraction, full_kelly * self.kelly_fraction)

    def update(self, profit):
        if not self.isPlayPrev:
            self.history.append(round(self.gold, 4))
            return

        if profit == 1:
            self.gold += self.bet * self.win_payout
        elif profit == -1:
            self.gold = max(0.0, self.gold - self.bet)

        self.peak_gold = max(self.peak_gold, self.gold)
        if self.drawdown_pct() >= self.max_drawdown_pct:
            self.drawdown_locked = True

        self.history.append(round(self.gold, 4))

    def calc_bet(
        self,
        isPlay,
        confidence=0.55,
        method="fractional_kelly",
        recent_accuracy=0.5,
        recent_count=0,
        full_accuracy=0.5,
    ):
        self.isPlayPrev = bool(isPlay) and not self.drawdown_locked
        if not self.isPlayPrev:
            self.bet = 0.0
            return

        if method == "fractional_kelly":
            requested_bet = self.calc_kelly_fraction(confidence) * self.gold
        elif method == "mean_reversion_50":
            base_bet = self.calc_kelly_fraction(confidence) * self.gold
            deviations = [abs(float(full_accuracy) - 0.5)]
            if recent_count:
                deviations.append(abs(float(recent_accuracy) - 0.5))
            average_deviation = sum(deviations) / len(deviations)
            multiplier = 0.5 + 3.0 * average_deviation
            requested_bet = base_bet * multiplier
        elif method == "fixed_fraction":
            requested_bet = 0.02 * self.gold
        elif method == "fixed_amount":
            requested_bet = 1.0
        else:
            self.bet = 0.0
            self.isPlayPrev = False
            return

        self.bet = min(self.gold, round(requested_bet, 2))


def _make_base_estimator(model_index):
    variant = model_index % 9
    if variant == 0:
        return "hgb", HistGradientBoostingClassifier(
            max_depth=4,
            min_samples_leaf=50,
            l2_regularization=1.0,
            max_iter=150,
            learning_rate=0.05,
            random_state=42 + model_index,
        )
    if variant == 1:
        return "mlp", make_pipeline(
            StandardScaler(),
            MLPClassifier(
                hidden_layer_sizes=(64, 32),
                activation="relu",
                alpha=0.0005,
                learning_rate_init=0.001,
                early_stopping=True,
                validation_fraction=0.15,
                max_iter=500,
                random_state=42 + model_index,
            ),
        )
    if variant == 2:
        return "gradient_boosting", GradientBoostingClassifier(
            n_estimators=150,
            learning_rate=0.05,
            max_depth=3,
            subsample=0.9,
            random_state=42 + model_index,
        )
    if variant == 3:
        return "xgboost", XGBClassifier(
            n_estimators=150,
            max_depth=4,
            learning_rate=0.05,
            subsample=0.9,
            colsample_bytree=0.9,
            min_child_weight=30,
            reg_lambda=2.0,
            objective="binary:logistic",
            eval_metric="logloss",
            n_jobs=-1,
            random_state=42 + model_index,
        )
    if variant == 4:
        return "extra_trees", ExtraTreesClassifier(
            n_estimators=180,
            max_depth=7,
            min_samples_leaf=30,
            class_weight="balanced",
            n_jobs=-1,
            random_state=42 + model_index,
        )
    if variant == 5:
        return "random_forest", RandomForestClassifier(
            n_estimators=180,
            max_depth=7,
            min_samples_leaf=30,
            class_weight="balanced",
            n_jobs=-1,
            random_state=42 + model_index,
        )
    if variant == 6:
        return "logreg", make_pipeline(
            StandardScaler(),
            LogisticRegression(
                max_iter=500,
                C=0.5,
                class_weight="balanced",
                random_state=42 + model_index,
            ),
        )
    if variant == 7:
        return "adaboost", AdaBoostClassifier(
            n_estimators=120,
            learning_rate=0.05,
            random_state=42 + model_index,
        )
    return "histgradient_boosting_2", HistGradientBoostingClassifier(
        max_depth=5,
        min_samples_leaf=30,
        l2_regularization=2.0,
        max_iter=220,
        learning_rate=0.03,
        random_state=42 + model_index,
    )


def build_full_data_slices(X_clean, y_clean, model_count=9):
    """Tạo 9 mô hình độc lập; mỗi mô hình nhận toàn bộ dữ liệu, không cắt theo horizon."""
    return [{
        "X": X_clean,
        "y": y_clean,
        "horizon": "full_data",
        "half_life_ratio": 1.0,
    }] * model_count


# Backward-compatible alias: scripts using the old name now also receive the full-data ensemble.
def build_multi_horizon_slices(X_clean, y_clean, model_count=9):
    return build_full_data_slices(X_clean, y_clean, model_count=model_count)


class TradingModel:
    def __init__(self, X_clean, y_clean, le, model_index=0, horizon="full_100%", half_life_ratio=0.35):
        model_name, estimator = _make_base_estimator(model_index)
        self.model_id = f"model_{model_index + 1:02d}"
        self.name = model_name
        self.horizon = horizon
        self.predict = None
        self.predict_fixed = None
        self.base_predict_fixed = None
        self.confidence = 0.0
        self.ensemble_agreement = 0.0
        self.le = le
        self.history = [0]

        self.clf_final, X_train_for_iso, self.val_accuracy = get_beauty_model(
            X_clean,
            y_clean,
            estimator,
            half_life_ratio=half_life_ratio,
            return_metrics=True,
        )
        self.iso_model = IsolationForest(contamination=0.01, random_state=42)
        self.iso_model.fit(X_train_for_iso)

        self.isReverse = False
        self.isPlay = False
        self.autoPlay = False
        self.autoScore = 0.0
        self.autoPolicy = AutoPlayPolicy()
        self.money_management_method = "fractional_kelly"
        self.recent_outcomes = deque(maxlen=30)
        self.contrarian_active = False
        self._tp_sl_locked = False
        self.last_sid = None
        self.mm = MoneyManager()

        self.tp = 50
        self.sl = -50
        self.isShow = True
        self.volume = 1000
        self.invest = 0

    def reset_session(self):
        self.history = [0]
        self.recent_outcomes.clear()
        self.autoPolicy.reset_session()
        self._tp_sl_locked = False
        self.isPlay = False
        self.autoScore = 0.0

    def prepare_prediction(self, new_data_sample, sid=None):
        """Bước 1: chạy model dự đoán thô & xác suất (chưa quyết định vào lệnh)."""
        if sid is not None:
            try:
                sid_int = int(sid)
                if self.last_sid is not None and sid_int - self.last_sid > 1:
                    self.reset_session()
                self.last_sid = sid_int
            except (TypeError, ValueError):
                pass

        label, confidence = evaluate_new_data(
            new_data_sample, self.clf_final, self.iso_model, self.le, threshold=0.50, return_details=True
        )
        self.predict = label
        self.confidence = confidence
        self.base_predict_fixed = 3 - self.predict if (self.predict and self.isReverse) else self.predict
        self.predict_fixed = self.base_predict_fixed
        if self.isReverse and self.predict is not None:
            print(f"[{self.name}] Reversing prediction: {self.predict} -> {self.predict_fixed}/n")

    def apply_prediction_strategy(self):
        self.contrarian_active = (
            self.money_management_method == "contrarian_50"
            and len(self.recent_outcomes) >= 30
            and sum(self.recent_outcomes) / len(self.recent_outcomes) > 0.5
        )
        if self.contrarian_active and self.base_predict_fixed:
            self.predict_fixed = 3 - self.base_predict_fixed
        else:
            self.predict_fixed = self.base_predict_fixed

    def finalize_decision(self, ensemble_agreement=1.0):
        """Bước 2: kết hợp đồng thuận ensemble và AutoPlayPolicy để quyết định cược."""
        self.ensemble_agreement = float(ensemble_agreement)
        bet_confidence = 1.0 - self.confidence if self.contrarian_active else self.confidence

        if self.autoPlay:
            if self._tp_sl_locked or self.mm.drawdown_locked or not self.predict:
                self.isPlay = False
                self.autoScore = 0.0
            else:
                self.isPlay, self.autoScore = self.autoPolicy.decide(
                    self.history,
                    confidence=bet_confidence,
                    ensemble_agreement=self.ensemble_agreement,
                    has_valid_prediction=bool(self.predict),
                )
        else:
            self.autoScore = self.autoPolicy.expected_edge(self.confidence) if self.predict else 0.0

        self.mm.calc_bet(
            self.isPlay,
            confidence=bet_confidence,
            method=(
                "fractional_kelly"
                if self.money_management_method == "contrarian_50"
                else self.money_management_method
            ),
            recent_accuracy=(sum(self.recent_outcomes) / len(self.recent_outcomes))
            if self.recent_outcomes
            else 0.5,
            recent_count=len(self.recent_outcomes),
            full_accuracy=(sum(1 for outcome in self.history[1:] if outcome == 1) / len(self.history[1:]))
            if len(self.history) > 1 else 0.5,
        )
        if self.predict and self.isPlay and self.volume and self.mm.bet > 0:
            self.invest = round(self.mm.bet * self.volume, 2)
        else:
            self.invest = 0

        print(
            f"[{self.name}] Predict: {self.predict}, Conf: {self.confidence:.3f}, "
            f"Agree: {self.ensemble_agreement:.2f}, Bet: {self.mm.bet}, "
            f"Gold: {self.mm.gold:.2f}, isPlay: {self.isPlay}, autoPlay: {self.autoPlay}"
        )

    def make_predict(self, new_data_sample, sid=None, ensemble_agreement=1.0):
        self.prepare_prediction(new_data_sample, sid=sid)
        self.apply_prediction_strategy()
        self.finalize_decision(ensemble_agreement=ensemble_agreement)

    def check(self, actual_label):
        isTrue = 1 if self.predict == actual_label else -1 if self.predict_fixed is not None else 0
        profit = 1 if self.predict_fixed == actual_label else -1 if self.predict_fixed is not None else 0
        base_outcome = (
            1 if self.base_predict_fixed == actual_label else -1
        ) if self.base_predict_fixed is not None else 0
        self.history.append(isTrue)

        if base_outcome in (-1, 1):
            self.recent_outcomes.append(1 if base_outcome == 1 else 0)

        if isTrue in (-1, 1):
            self.autoPolicy.observe(None, isTrue)

        price = np.cumsum(self.history)[-1]
        if price >= self.tp or price <= self.sl:
            self.isPlay = False
            self._tp_sl_locked = True

        self.mm.update(profit)
        self.predict = None
        self.predict_fixed = None
        self.base_predict_fixed = None
        self.confidence = 0.0

    def get_all_info(self):
        return {
            "modelId": self.model_id,
            "name": self.name,
            "horizon": self.horizon,
            "valAccuracy": round(float(self.val_accuracy), 4),
            "predict": self.predict_fixed,
            "confidence": round(float(self.confidence), 4),
            "ensembleAgreement": round(float(self.ensemble_agreement), 4),
            "ewmaWinRate": round(float(self.autoPolicy.ewma_win_rate), 4),
            "circuitBroken": bool(self.autoPolicy.circuit_broken),
            "drawdownPct": round(float(self.mm.drawdown_pct() * 100.0), 2),
            "history_tm": np.cumsum(self.history).tolist(),
            "history_mm": np.array(self.mm.history).tolist(),
            "bet": self.mm.bet,
            "gold": round(float(self.mm.gold), 4),
            "isPlay": self.isPlay,
            "isReverse": self.isReverse,
            "autoPlay": self.autoPlay,
            "moneyManagementMethod": self.money_management_method,
            "recentAccuracy": round(sum(self.recent_outcomes) / len(self.recent_outcomes), 4)
            if self.recent_outcomes
            else 0.5,
            "fullAccuracy": round(sum(1 for outcome in self.history[1:] if outcome == 1) / len(self.history[1:]), 4)
            if len(self.history) > 1 else 0.5,
            "recentSampleCount": len(self.recent_outcomes),
            "contrarianActive": self.contrarian_active,
            "autoScore": round(float(self.autoScore), 4),
            "autoActive": bool(self.autoPolicy.active),
            "tp": self.tp,
            "sl": self.sl,
            "isShow": self.isShow,
            "volume": self.volume,
            "invest": self.invest,
        }


class TMM:
    def __init__(self, slices_or_zipxy, le, feature_columns=None):
        self.feature_columns = list(feature_columns) if feature_columns else ["feat_0", "feat_1"]
        self.uses_rich_features = self.feature_columns != ["feat_0", "feat_1"]
        self.arr = []
        for idx, item in enumerate(slices_or_zipxy):
            if isinstance(item, dict):
                self.arr.append(
                    TradingModel(
                        item["X"],
                        item["y"],
                        le,
                        model_index=idx,
                        horizon=item.get("horizon", "full_100%"),
                        half_life_ratio=item.get("half_life_ratio", 0.35),
                    )
                )
            else:
                x, y = item
                self.arr.append(TradingModel(x, y, le, model_index=idx))

    def make_predict(self, new_data_sample, sid=None):
        for item in self.arr:
            item.prepare_prediction(new_data_sample, sid=sid)
            item.apply_prediction_strategy()

        votes = [item.predict_fixed for item in self.arr if item.predict_fixed is not None]
        for item in self.arr:
            if item.predict_fixed is None or not votes:
                agreement = 0.0
            else:
                agreement = sum(1 for v in votes if v == item.predict_fixed) / len(votes)
            item.finalize_decision(ensemble_agreement=agreement)

    def check(self, actual_label):
        for item in self.arr:
            item.check(actual_label)

    def get_all_info(self):
        return [item.get_all_info() for item in self.arr]

    def set_property(self, idx, prop, val):
        if not isinstance(idx, int) or isinstance(idx, bool) or not 0 <= idx < len(self.arr):
            return False

        item = self.arr[idx]
        rules = {
            "isPlay": (bool, lambda value: isinstance(value, bool)),
            "isReverse": (bool, lambda value: isinstance(value, bool)),
            "autoPlay": (bool, lambda value: isinstance(value, bool)),
            "isShow": (bool, lambda value: isinstance(value, bool)),
            "tp": (int, lambda value: isinstance(value, (int, float)) and value >= 0),
            "sl": (int, lambda value: isinstance(value, (int, float)) and value <= 0),
            "volume": (int, lambda value: isinstance(value, (int, float)) and value >= 0),
            "moneyManagementMethod": (str, lambda value: value in {
                "fractional_kelly",
                "mean_reversion_50",
                "contrarian_50",
                "fixed_fraction",
                "fixed_amount",
            }),
        }
        if prop not in rules:
            return False

        _, validator = rules[prop]
        if not validator(val):
            return False

        if prop == "isPlay" and val:
            item.autoPlay = False
            item._tp_sl_locked = False
        if prop == "autoPlay" and val:
            item._tp_sl_locked = False
            item.mm.drawdown_locked = False
            item.autoPolicy.reset_session()
        attribute = "money_management_method" if prop == "moneyManagementMethod" else prop
        setattr(item, attribute, val)
        return True


_tmm_instance = None
_tmm_lock = Lock()


def get_tmm_instance():
    global _tmm_instance
    if _tmm_instance is None:
        with _tmm_lock:
            if _tmm_instance is None:
                if os.path.exists(PROCESSED_PATH):
                    X_clean, y_clean, le, feature_cols = load_clean_bundle(PROCESSED_PATH)
                    if not feature_cols:
                        feature_cols = [f"feat_{i}" for i in range(X_clean.shape[1])]
                else:
                    df, data, label = load_data_from_pickle()
                    feature_cols = [col for col in df.columns if col not in ("sid", "target")]
                    X_clean, y_clean, le = clean_data(data, label)
                    save_clean(
                        {"X_clean": X_clean, "y_clean": y_clean, "le": le, "features": feature_cols},
                        PROCESSED_PATH,
                    )

                slices = build_full_data_slices(X_clean, y_clean, model_count=9)
                _tmm_instance = TMM(slices, le, feature_columns=feature_cols)
    return _tmm_instance

