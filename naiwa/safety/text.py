# SPDX-License-Identifier: Apache-2.0
"""Local checks on untrusted labels and edits. Never return a matched substring."""

from __future__ import annotations

import re
import threading
import unicodedata


class SafetyError(PermissionError):
    """A fixed diagnostic suitable for the gateway. No device strings or input."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def normalize(value: str) -> str:
    """Use only on inspection copies. Unicode input itself is never rewritten."""
    if value.isascii() and value.isprintable():
        return value.strip()
    value = unicodedata.normalize("NFKC", value)
    if value.isprintable():
        return value.strip()
    return "".join(c for c in value if unicodedata.category(c) not in {"Cc", "Cf", "Cs"}).strip()


# Preserve non-Latin combining marks (e.g. vowel signs), fold Latin accents.
_LATIN_MARK = re.compile(r"(?<=[a-z])[\u0300-\u036f]+")
_SEPARATOR = re.compile(r"[\W_]+")
_DIGIT = re.compile(r"\d")
_CLOCK = re.compile(r"(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:\.\d{1,3})?(?!\d)")
_NUMERIC = re.compile(r"\d(?:[\W_]*\d){3}")
_END_DIGITS = re.compile(r"(?:\d[\W_]*)+$")
_ABBREVIATIONS = frozenset(("otp", "totp", "pin", "pwd", "cvv", "cvc", "iban", "mfa", "2fa", "tfa"))
_SHORT = re.compile(
    r"(?<![a-z])(?:" + "|".join(r"[\W_]*".join(word) for word in _ABBREVIATIONS) + r")(?![a-z])"
)
_POSSIBLE_SHORT = re.compile("|".join(_ABBREVIATIONS))
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_UNSAFE_CHAR = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069\ud800-\udfff]")
# A label or description may itself carry an opaque credential.
_CREDENTIAL = re.compile(
    r"(?:\bbearer\s+\S+|(?:^|[^\w])(?:sk|pk|ghp|gho|github_pat|xox[baprs])[-_][\w-]{12,}"
    r"|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{5,}|(?:api[_ -]?key|token|secret)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)


def _fold(value: str) -> str:
    value = normalize(value).casefold()
    if value.isascii():
        return value
    no_accents = _LATIN_MARK.sub("", unicodedata.normalize("NFD", value))
    return unicodedata.normalize("NFC", no_accents)


def compact(value: str) -> str:
    return _SEPARATOR.sub("", _fold(value))


def stable_label(value: str) -> str:
    """Suppress a ticking time inside a static label for feedback only."""
    if ":" not in value:
        return value
    without_time = _CLOCK.sub("", value)
    return without_time.strip() if compact(without_time) else ""


def _words(value: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(compact(word) for word in value.split()))


# Short abbreviations need token boundaries so e.g. "shopping" remains visible.
_SECRETS = _words(
    """
    验证码 驗證碼 验证代码 驗證代碼 认证码 認證碼 校验码 校驗碼 安全码 安全碼 動態碼 动态码 一次性码
    登录码 登入碼 短信码 短信碼 简讯码 簡訊碼 短信验证 短信驗證 交易码 交易碼 配对码 配對碼
    密码 密碼 密钥 密鑰 私钥 私鑰 口令 助记词 助記詞 恢复短语 恢復短語 身份验证 身份驗證
    指纹验证 指紋驗證 人脸验证 人臉驗證 刷脸支付 银行卡 銀行卡 信用卡号 信用卡號
    支付详情 支付詳情 支付金额 支付金額 支付方式 支付验证 支付驗證 支付页 支付頁
    付款详情 付款詳情 付款金额 付款金額 付款方式 付款账户 付款帳戶 付款码 付款碼
    收款账户 收款帳戶 收款码 收款碼 应付金额 應付金額 收银台 收銀台 交易金额 交易金額
    password passcode passphrase privatekey secretkey recoveryphrase seedphrase apikey
    clientsecret securitytoken accesstoken refreshtoken authtoken verificationcode securitycode
    onetime logincode authcode authenticatorcode secretcode
    authenticationcode confirmationcode smscode pairingcode recoverycode accesscode
    creditcard cardnumber paymentdetails paymentmethod billingaddress cardholder
    otpinput otpcode otpfield otpview totpcode pincode pinentry pinpad enterpin
    contraseña codigodeverificacion codigodeseguridad senha codigodeverificacao
    motdepasse codedeverification kennwort passwort bestätigungscode sicherheitscode
    パスワード 認証コード 確認コード 暗証番号 ワンタイム 비밀번호 인증번호 인증코드
    пароль кодподтверждения كلمةالمرور رمزالتأكد رمزالتحقق पासवर्ड सत्यापनकोड
    katasandi kodeverifikasi mãxácminh mậtkhẩu
    """
)
_SECRET_PATTERN = re.compile("|".join(map(re.escape, _SECRETS)))


def sensitive(value: str) -> bool:
    if not value:
        return False
    folded = _fold(value)
    if _SHORT.search(folded) or _CREDENTIAL.search(folded):
        return True
    # Keep identifier boundaries that case folding erases, e.g. EnterOTPView.
    if _POSSIBLE_SHORT.search(folded):
        words = _CAMEL_BOUNDARY.sub(" ", normalize(value))
        if _SHORT.search(words.casefold()):
            return True
    if _DIGIT.search(folded) and _NUMERIC.search(_CLOCK.sub(" time ", folded)):
        return True
    key = _SEPARATOR.sub("", folded)
    return key in _ABBREVIATIONS or bool(_SECRET_PATTERN.search(key))


def validate_text(text: str) -> None:
    """Structural limits apply even to a locally reviewed non-credential edit."""
    if (
        type(text) is not str
        or not text
        or len(text) > 16_000
        or _UNSAFE_CHAR.search(text)
        or len(text.encode("utf-8")) > 16_000
    ):
        raise SafetyError("unsafe_text")


def guard_text(text: str) -> None:
    """Validate exact outbound text, without logging, truncating or normalizing it."""
    validate_text(text)
    if sensitive(text):
        raise SafetyError("unsafe_text")


# Keep a recognizer state, never the user's input history. The only possible
# retained strings are proper dictionary prefixes. Decimal values are counts.
_PREFIXES = frozenset(
    word[:i] for word in (*_SECRETS, *_ABBREVIATIONS) for i in range(1, len(word))
)
_LONGEST = max(map(len, _PREFIXES))
_SUFFIXES = frozenset(
    word[i:] for word in (*_SECRETS, *_ABBREVIATIONS) for i in range(1, len(word))
)
_START_DIGITS = re.compile(r"^(?:[\W_]*\d)+")


def following(value: str) -> tuple[str, int]:
    """Retain only a possible token ending and the digit count right of the cursor."""
    key = compact(value)
    beginning = next(
        (key[:i] for i in range(min(len(key), _LONGEST), 0, -1) if key[:i] in _SUFFIXES),
        "",
    )
    leading = _START_DIGITS.match(_CLOCK.sub(" time ", _fold(value)))
    return beginning, len(_DIGIT.findall(leading[0])) if leading else 0


def continuation(text: str, prefix: str = "", digits: int = 0) -> tuple[str, int]:
    """Advance a partial-code recognizer without retaining the original characters."""
    key = prefix + compact(text)
    if _SECRET_PATTERN.search(key) or key in _ABBREVIATIONS or _SHORT.search(prefix + _fold(text)):
        raise SafetyError("unsafe_text")
    folded = "0" * digits + _CLOCK.sub(" time ", _fold(text))
    if _NUMERIC.search(folded):
        raise SafetyError("unsafe_text")
    trailing = _END_DIGITS.search(folded)
    count = len(_DIGIT.findall(trailing[0])) if trailing else 0
    ending = next(
        (key[-i:] for i in range(min(len(key), _LONGEST), 0, -1) if key[-i:] in _PREFIXES),
        "",
    )
    return ending, count


class InputHistory:
    """Bounded state across clients sharing one device, including uncertain writes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._prefix = ""
        self._digits = 0

    def reset(self) -> None:
        with self._lock:
            self._prefix = ""
            self._digits = 0

    def check(self, text: str) -> None:
        """Preview a possible split code before prompting, without consuming it."""
        with self._lock:
            continuation(text, self._prefix, self._digits)

    def reserve(self, text: str, mode: str = "insert") -> None:
        """Call before dispatch. A failed or unconfirmed write must not undo protection."""
        with self._lock:
            if mode == "clear" and text == "":
                return  # Do not presume a clear succeeded.
            if mode not in ("insert", "replace"):
                raise SafetyError("unsafe_text")
            guard_text(text)
            self._prefix, self._digits = continuation(text, self._prefix, self._digits)


def _risk_pattern(labels: str) -> re.Pattern[str]:
    return re.compile("|".join(map(re.escape, _words(labels))))


# The isolated action of requesting a code is reviewable. Actual codes, fields,
# prompts, and unrecognized combinations stay behind the normal privacy block.
_REQUEST_CODE = re.compile(
    r"(?:(?:获取|獲取|发送|發送|重新发送|重新發送|重新获取|重新獲取|接收|请求|請求)"
    r"(?:短信|簡訊|动态|動態)?(?:验证码|驗證碼|校验码|校驗碼|安全码|安全碼)|"
    r"(?:get|send|resend|request|receive)(?:a|an)?"
    r"(?:verificationcode|securitycode|smscode|onetimecode|otp))"
)


def verification_request(label: str) -> bool:
    return 1 <= len(label) <= 64 and bool(_REQUEST_CODE.fullmatch(compact(label)))


_RISK = (
    (
        "payment",
        _risk_pattern(
            """
            支付 付款 转账 轉帳 转帐 汇款 匯款 下单 下單 确认订单 確認訂單 收款 购买 購買
            结账 結帳 结算 結算 付费 付費 续费 續費 充值 打赏 打賞 提现 提現 红包 紅包
            订阅 訂閱 交易 捐款 扣款 钱包 錢包 pay purchase buy checkout transfer subscribe
            donate placeorder ordernow billing pagar comprar transferir bezahlen kaufen
            überweisen payer acheter paiement verser acquista paga abbonati bayar beli
            支払 決済 購入 振込 注文 결제 구매 송금 оплат купить перевод دفع شراء تحويل
            भुगतान खरीदें thanh_toán
            """
        ),
    ),
    (
        "permission",
        _risk_pattern(
            """
            允许 允許 授权 授權 同意 授予 配对 配對 许可 許可 确认 確認 确定 確定 启用 啟用
            开启 開啟 安装 安裝 更新 绑定 綁定 信任 登录 登錄 登入 登出 退出登录 始终 始終
            仅此一次 僅此一次 添加设备 新增裝置
            allow permit grant consent accept agree enable install authorize authorise
            confirm trust signin login logout permission pairdevice
            permitir aceptar autorizar confirmar instalar erlauben zulassen bestätigen
            genehmigen autoriser accepter confirmer installer consenti conferma izinkan
            許可 連携 確定 承認 接続 ログイン 허용 승인 동의 확인 로그인 разрешить
            подтвердить установить سماح السماح موافقة تأكيد अनुमति स्वीकार cho_phép
            """
        ),
    ),
    (
        "send",
        _risk_pattern(
            """
            发送 發送 傳送 传送 寄出 發出 发出 发布 發佈 發布 转发 轉發 分享 回覆 回复 提交
            呼叫 拨打 撥打 上传 上傳 发表 發表 发帖 發帖 发言 發言 投递 投遞
            send share forward publish submit upload reply post call dial enviar compartir publicar
            senden teilen abschicken versenden antworten absenden anrufen hochladen veröffentlichen
            envoyer partager publier appeler invia condividi pubblica kirim bagikan
            送信 共有 投稿 発信 전송 보내기 공유 게시 제출 отправить поделиться опубликовать
            إرسال ارسال مشاركة نشر भेजें साझा gửi chia_sẻ
            """
        ),
    ),
    (
        "delete",
        _risk_pattern(
            """
            删除 刪除 移除 清空 清除 清理数据 清理資料 格式化 卸载 卸載 注销 註銷 丢弃 捨棄
            恢复出厂 恢復原廠 抹掉 覆盖 覆蓋 销毁 銷毀 撤销 撤銷
            delete remove wipe uninstall reset erase discard purge cleardata trash
            borrar eliminar apagar excluir löschen entfernen zurücksetzen supprimer effacer
            elimina cancella hapus 削除 消去 削除 초기화 삭제 지우기 удалить очистить
            حذف مسح हटाएं मिटाएं xoá
            """
        ),
    ),
)


def risk_label(value: str) -> str | None:
    key = compact(value)
    if _REQUEST_CODE.fullmatch(key):
        return "verification"
    for reason, pattern in _RISK:
        if pattern.search(key):
            return reason
    return None


def strongest(*reasons: str | None) -> str | None:
    """Nested or duplicated captions must never downgrade the more sensitive target."""
    for high in ("payment", "verification", "permission"):
        if high in reasons:
            return high
    for reason in reasons:
        if reason:
            return reason
    return None
