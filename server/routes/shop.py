# -*- coding: utf-8 -*-
"""商店/支付：单机模式**完全不实现**。

用户要求：登录、支付这些没必要照搬，返回空商品列表让客户端隐藏入口即可。
任何 Buy/Purchase 走 `routes/shop.py` 的通用兜底（errorType=9999 静默失败）。
"""
from __future__ import annotations

import json
import os
import time

import gamedata
import projectors
from domain import economy as economy_dom
from protocol import now_ms, parse_request
from routes import Request, Response, route
from templates import templates

from ._time import next_daily, next_monthly, next_weekly
from ._util import account_id_of, key_of, parse_req_optional, parse_req_strict, reply

_DEBUG_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", "shop-debug.log")


def _dbg(tag: str, obj) -> None:
    try:
        line = "[%s] %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), tag, json.dumps(obj, ensure_ascii=False, default=str))
        with open(_DEBUG_LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def _cash_shop_products() -> list[dict]:
    """CashShopInfo.ProductInfo from the official captured template.

    Every official product entry is exposed with a long active window so the
    client renders real packages (all have valid CashPackageTable rows and
    local assets) without expiry filtering. Paid-dia charge bundles are
    handled separately by the client from CashPackageTable/CashProductTable.
    """
    now = now_ms()
    end_far = now + 365 * 86400 * 1000
    tpl = templates.obj("CashShopInfo") or {}
    out: list[dict] = []
    seen: set[tuple[int, int, int]] = set()
    for e in (tpl.get("ProductInfo") or []):
        gid = int(e.get("GroupId") or 0)
        pid = int(e.get("Id") or 0)
        if gid <= 0 or pid <= 0:
            continue
        sg = int(e.get("SaleGroup") or 0)
        key = (gid, pid, sg)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "GroupId": gid,
            "Id": pid,
            "SaleGroup": sg,
            "StartTime": 0,
            "EndTime": max(int(e.get("EndTime") or 0), end_far),
            "EndDelayMinutes": int(e.get("EndDelayMinutes") or 0),
            "EventIndex": int(e.get("EventIndex") or 0),
        })
    return out


@route("ShopInfo")
def shop_info(req: Request) -> Response:
    return reply(req, "ShopInfo", projectors.project_shop_info(account_id_of(req)))


@route("ShopOpen")
def shop_open(req: Request) -> Response:
    return reply(req, "ShopOpen", {"PackReputationInfo": [], "IsTalentSkillDiscount": False})


@route("ShopBuy")
def shop_buy(req: Request) -> Response:
    r = parse_req_strict("ShopBuy", req)
    try:
        bundle, shops = economy_dom.shop_buy(account_id_of(req), r.get("ShopBuyInfo") or [])
    except ValueError as e:
        print(f"[ShopBuy] 购买失败: {e}")
        return reply(req, "ShopBuy", {"RewardInfoBundle": economy_dom.empty_bundle(), "ShopInfo": []}, error_type=1)
    return reply(req, "ShopBuy", {"RewardInfoBundle": bundle, "ShopInfo": shops})


@route("ShopSell")
def shop_sell(req: Request) -> Response:
    r = parse_req_strict("ShopSell", req)
    try:
        bundle = economy_dom.shop_sell(account_id_of(req), int(r.get("ShopId") or 0), r.get("ItemInfo") or [])
    except ValueError as e:
        print(f"[ShopSell] 出售失败: {e}")
        return reply(req, "ShopSell", {"RewardInfoBundle": economy_dom.empty_bundle()}, error_type=1)
    return reply(req, "ShopSell", {"RewardInfoBundle": bundle})


@route("CashShopInfo")
def cash_shop_info(req: Request) -> Response:
    now = now_ms()
    products = _cash_shop_products()
    _dbg("CashShopInfo", {"products": len(products), "groups": sorted({int(p["GroupId"]) for p in products})})
    return reply(req, "CashShopInfo", {
        "ProductInfo": products,
        "DailyResetTime": next_daily(now),
        "WeeklyResetTime": next_weekly(now),
        "MonthlyResetTime": next_monthly(now),
    })


@route("CashShopBuy")
def cash_shop_buy(req: Request) -> Response:
    r = parse_req_strict("CashShopBuy", req)
    _dbg("CashShopBuy.req", r)
    try:
        bundle = economy_dom.cash_shop_buy(
            account_id_of(req),
            int(r.get("GroupId") or 0),
            list(r.get("BuyInfo") or []),
        )
    except ValueError as e:
        _dbg("CashShopBuy.err", {"group": r.get("GroupId"), "buy": r.get("BuyInfo"), "error": str(e)})
        print(f"[CashShopBuy] 失败: {e}")
        return reply(
            req,
            "CashShopBuy",
            {"RewardInfoBundle": economy_dom.empty_bundle(), "FirstAutoReviveSetCharInvenIndex": 0},
            error_type=1,
        )
    _dbg("CashShopBuy.ok", {"group": r.get("GroupId"), "buy": r.get("BuyInfo"), "reward": bundle})
    return reply(
        req,
        "CashShopBuy",
        {"RewardInfoBundle": bundle, "FirstAutoReviveSetCharInvenIndex": 0},
    )


@route("ChargeCostInfo")
def charge_cost_info(req: Request) -> Response:
    from domain import events_daily as ed_dom
    r = parse_req_optional("ChargeCostInfo", req)
    res = ed_dom.charge_cost_info(account_id_of(req), list(r.get("ElementType") or []))
    return reply(req, "ChargeCostInfo", res)


@route("ShopFavoriteSave")
def shop_favorite_save(req: Request) -> Response:
    r = parse_req_strict("ShopFavoriteSave", req)
    economy_dom.shop_favorite_save(
        account_id_of(req),
        int(r.get("ShopId") or 0),
        int(r.get("ProductId") or 0),
        bool(r.get("IsAdd", True)),
    )
    return reply(req, "ShopFavoriteSave", {})


@route("ShopFavoriteMigration")
def shop_favorite_migration(req: Request) -> Response:
    r = parse_req_strict("ShopFavoriteMigration", req)
    favs = economy_dom.shop_favorite_migration(account_id_of(req), list(r.get("FavoriteInfo") or []))
    return reply(req, "ShopFavoriteMigration", {"FavoriteInfo": favs})
