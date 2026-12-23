from __future__ import annotations

import os
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .config import DATA_DIR, PROJECT_ROOT


def _load_env_file() -> Dict[str, str]:
    env_map: Dict[str, str] = {}
    env_path = PROJECT_ROOT / ".env"
    if not env_path.is_file():
        return env_map
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env_map[k.strip()] = v.strip().strip('"').strip("'")
    return env_map


def _get_setting(key: str, default: str = "") -> str:
    if os.environ.get(key):
        return os.environ[key]
    return _load_env_file().get(key, default)


def _fmt_pct(val: float) -> str:
    v = float(val or 0.0)
    return f"{'+' if v > 0 else ''}{v:.2f}%"


def _color_pct(val: float) -> str:
    v = float(val or 0.0)
    if v > 0:
        return "#dc2626"  # 臺股紅漲
    if v < 0:
        return "#16a34a"  # 臺股綠跌
    return "#334155"


def _render_picks_table(picks: List[Dict[str, Any]], title: str) -> str:
    if not picks:
        return f"<p style='color:#64748b;font-size:13px;'>{title}：今日無符合門檻標的。</p>"

    rows_html = []
    for p in picks:
        chg_color = _color_pct(p.get("change_pct", 0))
        inst5 = int(p.get("inst_5d_lots", 0) or 0)
        mgn5 = int(p.get("margin_5d_lots", 0) or 0)
        tags = " / ".join(p.get("chip_trend_tags", [])[:2])
        light = "🟢" if p.get("morning_light") == "green" else ("🟡" if p.get("morning_light") == "yellow" else "🔴")
        rows_html.append(
            f"""
            <tr>
              <td style="padding:8px 10px;border:1px solid #e2e8f0;font-weight:700;">{light} {p['code']} {p['name']}<br/><span style="font-size:11px;color:#64748b;font-weight:400;">{p['sector']} ・ {p['total_score']}分</span></td>
              <td style="padding:8px 10px;border:1px solid #e2e8f0;text-align:right;font-weight:700;color:{chg_color};">{p['close']}<br/><span style="font-size:11px;">{_fmt_pct(p.get('change_pct', 0))}</span></td>
              <td style="padding:8px 10px;border:1px solid #e2e8f0;text-align:center;">{p['entry_low']}～{p['entry_high']}<br/><span style="font-size:11px;color:#d97706;">上限 {p['chase_limit']}</span></td>
              <td style="padding:8px 10px;border:1px solid #e2e8f0;text-align:center;color:#dc2626;font-weight:700;">{p['target_1']} / {p['target_2']}</td>
              <td style="padding:8px 10px;border:1px solid #e2e8f0;text-align:center;color:#16a34a;font-weight:700;">{p['stop_loss']}</td>
              <td style="padding:8px 10px;border:1px solid #e2e8f0;font-size:12px;">法人 {inst5:+,d}張 / 資 {mgn5:+,d}<br/><span style="color:#0284c7;">{tags}</span></td>
            </tr>
            """
        )

    return f"""
    <h3 style="margin:18px 0 8px;font-size:15px;color:#0f172a;">{title}</h3>
    <table style="width:100%;border-collapse:collapse;font-size:13px;background:#ffffff;">
      <thead>
        <tr style="background:#f1f5f9;color:#334155;">
          <th style="padding:8px 10px;border:1px solid #e2e8f0;text-align:left;">標的 / 評分</th>
          <th style="padding:8px 10px;border:1px solid #e2e8f0;text-align:right;">收盤</th>
          <th style="padding:8px 10px;border:1px solid #e2e8f0;text-align:center;">建議買進</th>
          <th style="padding:8px 10px;border:1px solid #e2e8f0;text-align:center;">目標 T1 / T2</th>
          <th style="padding:8px 10px;border:1px solid #e2e8f0;text-align:center;">停損價</th>
          <th style="padding:8px 10px;border:1px solid #e2e8f0;text-align:left;">5日籌碼趨勢</th>
        </tr>
      </thead>
      <tbody>{"".join(rows_html)}</tbody>
    </table>
    """


def render_report_email(report: Dict[str, Any]) -> Tuple[str, str]:
    """Build (subject, html_body) for evening / midnight / morning report."""
    session = report.get("session", "evening")
    trade_date = report.get("trade_date", "")
    thermo = report.get("thermometer", {})
    score = float(thermo.get("score", 50.0))
    zone = thermo.get("zone", "")

    session_title = {
        "close": "🔔 14:30 收盤報",
        "evening": "🌙 21:00 晚報",
        "midnight": "🛌 00:00 睡前報",
        "morning": "☀️ 06:00 早報",
    }.get(session, "投研報告")

    subject = f"【臺股 AI 投資團隊】{trade_date} {session_title}｜市場溫度 {score:.1f}°（{zone}）"

    dt_picks = report.get("day_trade_picks", [])
    dt_under = [p for p in dt_picks if float(p.get("close", 0)) < 200.0]
    dt_over = [p for p in dt_picks if float(p.get("close", 0)) >= 200.0]
    sw_picks = report.get("swing_picks", [])

    factors_rows = "".join(
        f"<li style='margin:3px 0;'><strong>{f['name']}（{f['weight']}%）</strong>：{f['score']} 分 — {f['detail']}</li>"
        for f in thermo.get("factors", [])
    )

    delta_html = ""
    if session in ("midnight", "morning") and thermo.get("morning_delta"):
        d = float(thermo["morning_delta"])
        delta_html = f" <span style='color:{_color_pct(d)};font-weight:700;'>（{d:+.1f}° 修正）</span>"

    dashboard_url = _get_setting("DASHBOARD_URL", "https://calvin1006kimo-commits.github.io/tw-stock-team/")
    val = report.get("validation") or {}
    val_html = ""
    if val and val.get("summary"):
        v_st = val.get("status", "PASS")
        v_bg = "#ecfdf5" if v_st == "PASS" else ("#fffbeb" if v_st == "WARN" else "#fef2f2")
        v_bd = "#86efac" if v_st == "PASS" else ("#fcd34d" if v_st == "WARN" else "#fca5a5")
        v_items = "".join(
            f"<li style='margin:2px 0;'>{'✅' if c['status']=='PASS' else ('⚠️' if c['status']=='WARN' else '❌')} <strong>{c['name']}</strong>：{c['detail']}</li>"
            for c in val.get("checks", [])
        )
        val_html = f"""
        <div style="background:{v_bg};border:1px solid {v_bd};border-radius:10px;padding:12px 14px;margin-bottom:14px;font-size:12.5px;">
          <div style="font-weight:800;margin-bottom:6px;">{val['summary']}</div>
          <ul style="margin:0;padding-left:18px;color:#334155;">{v_items}</ul>
        </div>
        """

    ni = report.get("news_intel") or {}
    news_html = ""
    if ni and (ni.get("bullish_picks") or ni.get("bearish_alerts")):
        bull_li = "".join(
            f"<li style='margin:3px 0;'><strong style='color:#dc2626;'>📈 {p['code']} {p['name']}</strong>（收 {p['close']}／消息 {p['news_score']} 分）：{p['catalysts'][0] if p.get('catalysts') else ''} → 買 {p['entry_low']}～{p['entry_high']} / 目標 {p['target_1']}</li>"
            for p in (ni.get("bullish_picks") or [])[:3]
        )
        bear_li = "".join(
            f"<li style='margin:3px 0;'><strong style='color:#16a34a;'>📉 {p['code']} {p['name']}</strong>（收 {p['close']}／消息 {p['news_score']} 分）：{p['catalysts'][0] if p.get('catalysts') else ''} → 防守 {p['stop_loss']}</li>"
            for p in (ni.get("bearish_alerts") or [])[:3]
        )
        news_html = f"""
        <div style="background:#f8fafc;border:1px solid #cbd5e1;border-radius:10px;padding:12px 14px;margin-top:16px;font-size:12.5px;">
          <div style="font-weight:800;font-size:14px;margin-bottom:6px;">📰 消息面題材獵手（已搜集 {ni.get('total_articles', 0)} 則即時新聞｜利多 {ni.get('bullish_news_count', 0)} / 利空 {ni.get('bearish_news_count', 0)}）</div>
          <div style="font-weight:700;color:#dc2626;margin-top:4px;">看漲題材推薦：</div>
          <ul style="margin:4px 0 8px;padding-left:18px;">{bull_li}</ul>
          <div style="font-weight:700;color:#16a34a;">看跌／避險警戒：</div>
          <ul style="margin:4px 0 0;padding-left:18px;">{bear_li}</ul>
        </div>
        """

    html = f"""
    <!DOCTYPE html>
    <html lang="zh-Hant">
    <body style="margin:0;padding:18px;background:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'PingFang TC','Noto Sans TC',sans-serif;color:#0f172a;">
      <div style="max-width:780px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:20px;">
        <h2 style="margin:0 0 6px;color:#0f172a;">📊 臺股 AI 投資團隊｜{trade_date} {session_title}</h2>
        <p style="margin:0 0 14px;font-size:13.5px;color:#334155;">{report.get('market_summary', '')}</p>
        {val_html}

        <div style="background:#f8fafc;border:1px solid #cbd5e1;border-radius:10px;padding:14px;margin-bottom:14px;">
          <div style="font-size:16px;font-weight:800;">🌡️ 市場信心溫度計：{score:.1f}° — {thermo.get('emoji', '')} {zone}{delta_html}</div>
          <p style="margin:6px 0 8px;font-size:13px;color:#0369a1;"><strong>🛡️ 風控指令：</strong>{report.get('risk_guidance', '')}</p>
          <ul style="margin:0;padding-left:18px;font-size:12.5px;color:#475569;">{factors_rows}</ul>
        </div>

        {_render_picks_table(dt_under, "⚡ 隔日沖名單｜💵 200 元以下精選（5 檔）")}
        {_render_picks_table(dt_over, "⚡ 隔日沖名單｜💎 200 元以上精選（5 檔）")}
        {_render_picks_table(sw_picks, "📈 推薦買進名單（短波段 3–15 交易日）")}
        {news_html}

        <p style="margin-top:20px;padding-top:12px;border-top:1px solid #e2e8f0;font-size:12px;color:#64748b;">
          完整互動式 K 線圖、個股診斷與回歸測試實驗室請開啟線上儀表板：<a href="{dashboard_url}" style="color:#0284c7;">{dashboard_url}</a><br/>
          ⚠️ 本報告由自動化投研系統產出，僅供研究參考，不構成投資建議。
        </p>
      </div>
    </body>
    </html>
    """
    return subject, html


def save_and_maybe_send_report_email(report: Dict[str, Any]) -> Tuple[bool, str, Path]:
    """Always export latest HTML email to data/, and send via Gmail SMTP if configured in .env."""
    subject, html = render_report_email(report)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DATA_DIR / f"email_{report.get('session', 'evening')}_latest.html"
    out_path.write_text(html, encoding="utf-8")

    smtp_user = _get_setting("GMAIL_SMTP_USER")
    smtp_pass = _get_setting("GMAIL_SMTP_APP_PASSWORD")
    to_addr = _get_setting("REPORT_EMAIL_TO", smtp_user)

    if not smtp_user or not smtp_pass or not to_addr:
        return False, "尚未設定 .env 的 Gmail SMTP 應用程式密碼（已產生 HTML 報表檔）", out_path

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = to_addr
    msg.attach(MIMEText(html, "html", "utf-8"))

    try:
        ca = "/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None
        ctx = ssl.create_default_context(cafile=ca) if ca else ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15, context=ctx) as server:
            server.login(smtp_user, smtp_pass)
            server.sendmail(smtp_user, [to_addr], msg.as_string())
        return True, f"已自動寄出信件至 {to_addr}", out_path
    except Exception as exc:
        return False, f"SMTP 寄信失敗（{exc}）", out_path


def send_validator_alert_email(trade_date: str, session: str, validation: Dict[str, Any]) -> Tuple[bool, str]:
    """Send an alert email when the Data Validator blocks a broken/empty report."""
    smtp_user = _get_setting("GMAIL_SMTP_USER")
    smtp_pass = _get_setting("GMAIL_SMTP_APP_PASSWORD")
    to_addr = _get_setting("REPORT_EMAIL_TO", smtp_user)
    if not smtp_user or not smtp_pass or not to_addr:
        return False, "未設定 SMTP，僅記錄於本機日誌"

    failed_items = "".join(
        f"<li style='margin:4px 0;color:#b91c1c;'>❌ <strong>{c['name']}</strong>：{c['detail']}</li>"
        for c in validation.get("checks", [])
        if c.get("status") == "FAIL"
    )
    subject = f"【🚨 資料驗證師攔截警報】{trade_date} ({session}) 報表異常已自動退件"
    html = f"""
    <!DOCTYPE html>
    <html lang="zh-Hant">
    <body style="font-family:-apple-system,BlinkMacSystemFont,'PingFang TC',sans-serif;padding:18px;background:#fef2f2;color:#0f172a;">
      <div style="max-width:680px;margin:0 auto;background:#ffffff;border:2px solid #ef4444;border-radius:12px;padding:20px;">
        <h2 style="margin:0 0 8px;color:#b91c1c;">🚨 🕵️ 資料驗證師已自動攔截異常報表</h2>
        <p style="margin:0 0 12px;font-size:14px;">
          系統剛嘗試產出 <strong>{trade_date}（{session}）</strong> 報表，但驗證師偵測到以下嚴重問題，已<strong>強制退件刪除</strong>（網頁將維持上一份驗證通過的正常報表，不會顯示空白或錯誤資料）：
        </p>
        <ul style="padding-left:18px;font-size:13.5px;">{failed_items}</ul>
        <p style="margin-top:14px;font-size:12.5px;color:#64748b;">
          核驗時間：{validation.get('checked_at', '')}｜可信度：{validation.get('trust_score', 0)}/100
        </p>
      </div>
    </body>
    </html>
    """
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = to_addr
    msg.attach(MIMEText(html, "html", "utf-8"))
    try:
        ca = "/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None
        ctx = ssl.create_default_context(cafile=ca) if ca else ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15, context=ctx) as server:
            server.login(smtp_user, smtp_pass)
            server.sendmail(smtp_user, [to_addr], msg.as_string())
        return True, f"已寄出驗證師攔截警報至 {to_addr}"
    except Exception as exc:
        return False, f"警報寄信失敗（{exc}）"
