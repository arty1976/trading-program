"""
Korea Investment & Securities (KIS) Virtual Broker Adapter implementation.
Handles authentication, order submissions, positions, and open orders with pagination support.
"""

import os
import json
import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any
import httpx

from backend.config import get_settings
from backend.security.masking import mask_string
from backend.utils.exceptions import (
    APIConnectionError,
    KISRateLimitError,
    KISOrderRejectedError,
    KISResponseError,
)

logger = logging.getLogger(__name__)


class KISVirtualAdapter:
    """
    Concrete implementation of BrokerAdapterInterface using KIS OpenAPI.
    Handles virtual (mock) environment.
    """

    def __init__(self) -> None:
        self.settings = get_settings()

        # Enforce virtual-only gate for KISVirtualAdapter
        if self.settings.TRADING_MODE != "kis_virtual" or self.settings.KIS_ENV != "virtual":
            raise APIConnectionError(
                "KISVirtualAdapter only supports TRADING_MODE=kis_virtual and KIS_ENV=virtual"
            )

        self._token_lock = asyncio.Lock()

        # Ensure state directory exists and point token cache there
        os.makedirs("state", exist_ok=True)
        self.cache_file = os.path.join("state", ".kis_token_cache.json")

        self.base_url = "https://openapivts.koreainvestment.com:29443"

    async def get_token(self) -> str:
        """
        Retrieves a valid KIS OAuth access token.
        Uses a local file cache to prevent rate limiting across process restarts.
        """
        async with self._token_lock:
            # 1. Try reading from cache file
            if os.path.exists(self.cache_file):
                try:
                    with open(self.cache_file, "r") as f:
                        cache = json.load(f)
                    expired_at = datetime.fromisoformat(cache["expired_at"])
                    # Buffer 1 hour to prevent using a near-expired token
                    import datetime as dt
                    now = datetime.now(ZoneInfo("Asia/Seoul"))
                    if expired_at > now + dt.timedelta(hours=1):
                        logger.debug("Using cached KIS access token.")
                        return cache["access_token"]
                except Exception as e:
                    logger.warning(f"Failed to read token cache: {e}")

            # 2. Fetch fresh token from KIS API
            logger.info("Requesting fresh KIS access token...")
            if not self.settings.KIS_APP_KEY or not self.settings.KIS_APP_SECRET:
                raise APIConnectionError("Missing KIS_APP_KEY or KIS_APP_SECRET settings")

            url = f"{self.base_url}/oauth2/tokenP"
            payload = {
                "grant_type": "client_credentials",
                "appkey": self.settings.KIS_APP_KEY,
                "appsecret": self.settings.KIS_APP_SECRET,
            }

            try:
                async with httpx.AsyncClient() as client:
                    response = await client.post(url, json=payload, timeout=10.0)
                    response.raise_for_status()
                    data = response.json()
            except Exception as e:
                msg = f"Failed KIS OAuth request: {e}"
                logger.error(msg)
                raise APIConnectionError(msg) from e

            # Log successful token retrieval without printing the token value
            logger.info("Received KIS access token successfully.")

            # Verify response
            access_token = data.get("access_token")
            if not access_token:
                raise APIConnectionError("KIS OAuth response did not contain access_token")

            # Store in cache
            expires_in_seconds = data.get("expires_in", 86400)
            now = datetime.now(ZoneInfo("Asia/Seoul"))
            # Subtract 60 seconds buffer
            expired_at = now + datetime.timedelta(seconds=expires_in_seconds - 60) if hasattr(datetime, "timedelta") else now + datetime.now(ZoneInfo("Asia/Seoul")).tzinfo.utcoffset(now) # standard delta addition
            
            # Simple timedelta fallback
            import datetime as dt
            expired_at = now + dt.timedelta(seconds=expires_in_seconds - 60)

            try:
                tmp_file = self.cache_file + ".tmp"
                with open(tmp_file, "w") as f:
                    json.dump({
                        "access_token": access_token,
                        "expired_at": expired_at.isoformat()
                    }, f)
                os.replace(tmp_file, self.cache_file)
            except Exception as e:
                logger.warning(f"Failed to write KIS token cache atomically: {e}")

            return access_token

    async def get_hashkey(self, payload: dict[str, Any]) -> str:
        """
        Retrieves a hashkey from KIS for POST requests.
        """
        if not self.settings.KIS_APP_KEY or not self.settings.KIS_APP_SECRET:
            raise APIConnectionError("Missing KIS_APP_KEY or KIS_APP_SECRET settings")

        url = f"{self.base_url}/oauth2/HASHKEY"
        headers = {
            "content-type": "application/json",
            "appkey": self.settings.KIS_APP_KEY,
            "appsecret": self.settings.KIS_APP_SECRET,
        }

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(url, headers=headers, json=payload, timeout=10.0)
                response.raise_for_status()
                data = response.json()
        except Exception as e:
            msg = f"Failed KIS hashkey request: {e}"
            logger.error(msg)
            raise APIConnectionError(msg) from e

        hashkey = data.get("HASHKEY")
        if not hashkey:
            raise KISResponseError("KIS hashkey response did not contain HASHKEY")

        return hashkey

    async def submit_order(
        self,
        symbol: str,
        decision: str,
        quantity: int,
        price: float,
        client_order_id: str,
    ) -> dict[str, Any]:
        """Submits a cash order to KIS."""
        token = await self.get_token()

        url = f"{self.base_url}/uapi/domestic-stock/v1/trading/order-cash"

        # Determine TR_ID
        is_virtual = self.settings.TRADING_MODE == "kis_virtual"
        if decision == "BUY":
            tr_id = "VTTC0801U" if is_virtual else "TTTC0801U"
        elif decision == "SELL" or decision == "REDUCE" or decision == "EXIT":
            tr_id = "VTTC0802U" if is_virtual else "TTTC0802U"
        else:
            raise APIConnectionError(f"Unsupported decision: {decision}")

        headers = {
            "content-type": "application/json",
            "authorization": f"Bearer {token}",
            "appkey": self.settings.KIS_APP_KEY,
            "appsecret": self.settings.KIS_APP_SECRET,
            "tr_id": tr_id,
            "custtype": "P",
        }

        payload = {
            "CANO": self.settings.KIS_ACCOUNT_NO,
            "ACNT_PRDT_CD": self.settings.KIS_PRODUCT_CODE or "01",
            "PDNO": symbol,
            "ORD_DVSN": "00",  # Limit price ('00')
            "ORD_QTY": str(quantity),
            "ORD_UNPR": str(int(price)),
            "ALGO_NO": "",
        }

        # Retrieve hashkey if required
        if getattr(self.settings, "KIS_HASHKEY_REQUIRED", True):
            hashkey = await self.get_hashkey(payload)
            headers["hashkey"] = hashkey

        # Masked logger info
        logger.info(f"Submitting KIS order: client_order_id={client_order_id}, symbol={symbol}, tr_id={tr_id}")
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(url, headers=headers, json=payload, timeout=15.0)
                if response.status_code == 429:
                    raise KISRateLimitError("KIS API Rate limit exceeded (429)")
                response.raise_for_status()
                data = response.json()
        except KISRateLimitError:
            raise
        except httpx.HTTPStatusError as e:
            raise APIConnectionError(f"KIS order API HTTP error: {e}") from e
        except Exception as e:
            raise APIConnectionError(f"KIS order submission unexpected error: {e}") from e

        # Check return code
        rt_cd = data.get("rt_cd")
        msg = data.get("msg1", "No KIS message")
        msg_cd = data.get("msg_cd", "")
        if rt_cd != "0":
            # Check for rate limit error code
            if msg_cd in ("EGW00201", "EGW00203"):
                raise KISRateLimitError(f"KIS API Rate limit (msg_cd={msg_cd}): {msg}")
            raise KISOrderRejectedError(f"KIS order rejected: [{rt_cd}] {msg}")

        output = data.get("output", {})
        broker_order_id = output.get("ODNO")
        if not broker_order_id:
            raise KISResponseError("KIS order response missing broker order ID (ODNO)")

        logger.info(f"KIS order submission succeeded. broker_order_id={broker_order_id}")
        return {
            "broker_order_id": broker_order_id,
            "status": "ACCEPTED",
            "tr_id": tr_id,
            "msg_cd": msg_cd,
            "msg": msg,
        }

    async def get_positions(self) -> list[dict[str, Any]]:
        """Fetches account positions with pagination handling."""
        token = await self.get_token()
        url = f"{self.base_url}/uapi/domestic-stock/v1/trading/inquire-balance"

        is_virtual = self.settings.TRADING_MODE == "kis_virtual"
        tr_id = "VTTC8434R" if is_virtual else "TTTC8434R"

        headers = {
            "content-type": "application/json",
            "authorization": f"Bearer {token}",
            "appkey": self.settings.KIS_APP_KEY,
            "appsecret": self.settings.KIS_APP_SECRET,
            "tr_id": tr_id,
            "custtype": "P",
        }

        positions = []
        ctx_fk = ""
        ctx_nk = ""
        tr_cont = "N"  # Start with No continuous request

        while True:
            params = {
                "CANO": self.settings.KIS_ACCOUNT_NO,
                "ACNT_PRDT_CD": self.settings.KIS_PRODUCT_CODE or "01",
                "AFHR_FLG": "N",
                "OFL_YN": "N",
                "INQR_DVSN": "02",
                "UNPR_DVSN": "01",
                "FUND_STTL_ICLD_YN": "N",
                "FNCG_AMT_AUTO_RDPT_YN": "N",
                "PRCS_DVSN": "00",
                "CTX_AREA_FK100": ctx_fk,
                "CTX_AREA_NK100": ctx_nk,
            }

            headers["tr_cont"] = tr_cont

            try:
                async with httpx.AsyncClient() as client:
                    response = await client.get(url, headers=headers, params=params, timeout=15.0)
                    response.raise_for_status()
                    data = response.json()
            except Exception as e:
                raise APIConnectionError(f"KIS inquire balance failed: {e}") from e

            # Parse results
            rt_cd = data.get("rt_cd")
            if rt_cd != "0":
                raise APIConnectionError(f"KIS balance inquire rejected: [{rt_cd}] {data.get('msg1')}")

            # Mapping output1
            for pos in data.get("output1", []):
                qty = int(pos.get("hldg_qty", 0))
                if qty > 0:
                    positions.append({
                        "symbol": pos.get("pdno"),
                        "quantity": qty,
                        "avg_price": float(pos.get("pchs_avg_pric", 0.0))
                    })

            # Check pagination
            tr_cont_resp = response.headers.get("tr_cont", "")
            # Check both headers and response json
            ctx_fk = data.get("ctx_area_fk100", "").strip()
            ctx_nk = data.get("ctx_area_nk100", "").strip()

            if tr_cont_resp in ("D", "Y") and ctx_fk:
                tr_cont = "D"
            else:
                break

        return positions

    async def get_open_orders(self) -> list[dict[str, Any]]:
        """
        Fetches active open orders from KIS.
        Resolves KIS 'odno' (broker_order_id) to our 'client_order_id' using internal DB.
        """
        token = await self.get_token()
        url = f"{self.base_url}/uapi/domestic-stock/v1/trading/inquire-nccs-order"

        is_virtual = self.settings.TRADING_MODE == "kis_virtual"
        tr_id = "VTTC8047R" if is_virtual else "TTTC8047R"

        headers = {
            "content-type": "application/json",
            "authorization": f"Bearer {token}",
            "appkey": self.settings.KIS_APP_KEY,
            "appsecret": self.settings.KIS_APP_SECRET,
            "tr_id": tr_id,
            "custtype": "P",
        }

        open_orders = []
        ctx_fk = ""
        ctx_nk = ""
        tr_cont = "N"

        # Fetch KIS active orders
        while True:
            params = {
                "CANO": self.settings.KIS_ACCOUNT_NO,
                "ACNT_PRDT_CD": self.settings.KIS_PRODUCT_CODE or "01",
                "INQR_DVSN": "00",
                "OIER_FLG": "2",  # 2: Unexecuted (nccs)
                "UNPR_DVSN": "01",
                "PRCS_DVSN": "00",
                "CTX_AREA_FK100": ctx_fk,
                "CTX_AREA_NK100": ctx_nk,
            }

            headers["tr_cont"] = tr_cont

            try:
                async with httpx.AsyncClient() as client:
                    response = await client.get(url, headers=headers, params=params, timeout=15.0)
                    response.raise_for_status()
                    data = response.json()
            except Exception as e:
                raise APIConnectionError(f"KIS inquire open orders failed: {e}") from e

            rt_cd = data.get("rt_cd")
            if rt_cd != "0":
                raise APIConnectionError(f"KIS open orders inquire rejected: [{rt_cd}] {data.get('msg1')}")

            for ord_data in data.get("output", []):
                unexecuted_qty = int(ord_data.get("rmn_qty", 0))
                if unexecuted_qty > 0:
                    open_orders.append({
                        "broker_order_id": ord_data.get("odno"),
                        "status": "SUBMITTED",  # Maps KIS open order to standard SUBMITTED status
                        "executed_quantity": int(ord_data.get("tot_ccld_qty", 0))
                    })

            # Check pagination
            tr_cont_resp = response.headers.get("tr_cont", "")
            ctx_fk = data.get("ctx_area_fk100", "").strip()
            ctx_nk = data.get("ctx_area_nk100", "").strip()

            if tr_cont_resp in ("D", "Y") and ctx_fk:
                tr_cont = "D"
            else:
                break

        if not open_orders:
            return []

        # Resolve broker_order_id -> client_order_id using DB session
        from backend.db.session import get_session
        from backend.db.models import Order
        from sqlalchemy import select

        broker_ids = [o["broker_order_id"] for o in open_orders]
        
        try:
            async with get_session() as session:
                stmt = select(Order).where(Order.broker_order_id.in_(broker_ids))
                result = await session.execute(stmt)
                db_orders = result.scalars().all()
                broker_to_client = {ord.broker_order_id: ord.client_order_id for ord in db_orders}
        except Exception as e:
            logger.error(f"Failed to query DB order matching maps in adapter: {e}")
            broker_to_client = {}

        normalized_orders = []
        for o in open_orders:
            client_id = broker_to_client.get(o["broker_order_id"])
            if client_id:
                normalized_orders.append({
                    "client_order_id": client_id,
                    "status": o["status"],
                    "executed_quantity": o["executed_quantity"]
                })
            else:
                # Log warning for untracked broker orders, and expose it with broker_order_id as fallback
                logger.warning(f"Untracked KIS open order found in broker: odno={o['broker_order_id']}")
                normalized_orders.append({
                    "client_order_id": o["broker_order_id"],  # fallback to broker_order_id
                    "status": o["status"],
                    "executed_quantity": o["executed_quantity"]
                })

        return normalized_orders
