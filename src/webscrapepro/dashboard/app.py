"""Interactive Streamlit Dashboard for WebScrapePro."""

from __future__ import annotations

import io
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from webscrapepro.alerts.emailer import EmailNotifier
from webscrapepro.alerts.engine import AlertEngine
from webscrapepro.analysis.metrics import analyze_price_series, compute_moving_average_series
from webscrapepro.config import load_settings
from webscrapepro.db.repository import PriceTrackerRepository
from webscrapepro.db.session import create_session_factory, init_db, session_scope
from webscrapepro.services.demo import seed_demo_workspace
from webscrapepro.services.tracker import TrackingService

st.set_page_config(
    page_title="WebScrapePro — Price Intelligence Dashboard",
    page_icon="📉",
    layout="wide",
)


def main() -> None:
    settings = load_settings()
    engine = init_db(settings.db_url)
    session_factory = create_session_factory(engine)

    st.title("WebScrapePro — E-Commerce Price Tracker & Alert Engine")
    st.caption("Multi-site adapter scraping, SQLite time-series storage, trend analysis, and SMTP alert management.")

    with st.sidebar:
        st.header("Controls")
        if st.button("Seed / Refresh 24-Product Demo", width="stretch"):
            summary = seed_demo_workspace(session_factory, settings.mock_sites_dir)
            st.success(f"Seeded {summary.products_count} products across {summary.sites_count} sites.")

        if st.button("Run Scrape Cycle Now", type="primary", width="stretch"):
            service = TrackingService(settings=settings, session_factory=session_factory)
            res = service.scrape_site()
            st.info(
                f"Scraped {res.succeeded}/{res.attempted} products | "
                f"Inserted: {res.inserted_records} | Deduplicated: {res.deduplicated_records} | "
                f"Alerts sent: {len(res.deliveries)}"
            )

        with session_scope(session_factory) as session:
            repo = PriceTrackerRepository(session)
            sites = repo.list_sites()
            site_options = ["All"] + [s.name for s in sites]
        selected_site = st.selectbox("Filter by Site", site_options)

    with session_scope(session_factory) as session:
        repo = PriceTrackerRepository(session)
        products = repo.list_products(site_name=None if selected_site == "All" else selected_site)

        if not products:
            st.warning("No products tracked yet. Click 'Seed / Refresh 24-Product Demo' in the sidebar to begin.")
            engine.dispose()
            return

        summaries = []
        for prod in products:
            hist = repo.get_price_history(prod.id)
            summaries.append(
                analyze_price_series(
                    product_id=prod.id,
                    product_name=prod.name,
                    site_name=prod.site.name,
                    currency=prod.currency,
                    history=hist,
                )
            )

        atl_count = sum(1 for s in summaries if s.is_at_all_time_low)
        falling_count = sum(1 for s in summaries if s.trend_direction == "falling")
        active_alerts = repo.list_alerts(active_only=True)

        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Tracked Products", len(summaries))
        col2.metric("At All-Time Low", atl_count)
        col3.metric("Price Falling", falling_count)
        col4.metric("Active Alerts", len(active_alerts))

        st.subheader("Price History & Moving Average Analysis")
        product_labels = {f"#{p.id} — {p.name} ({p.site.name})": p for p in products}
        selected_label = st.selectbox("Select Product", list(product_labels.keys()))
        chosen = product_labels[selected_label]
        chosen_history = repo.get_price_history(chosen.id)
        chosen_summary = next(s for s in summaries if s.product_id == chosen.id)
        chosen_alerts = repo.list_alerts(product_id=chosen.id, active_only=True)

        ma_df = compute_moving_average_series(chosen_history)
        if not ma_df.empty:
            melted = ma_df.melt(
                id_vars=["scraped_at"],
                value_vars=["price", "ma_7d", "ma_30d"],
                var_name="Series",
                value_name="Price",
            )
            melted["Series"] = melted["Series"].map(
                {"price": "Observed Price", "ma_7d": "7-Day MA", "ma_30d": "30-Day MA"}
            )
            chart = (
                alt.Chart(melted)
                .mark_line(point=True)
                .encode(
                    x=alt.X("scraped_at:T", title="Date"),
                    y=alt.Y("Price:Q", title=f"Price ({chosen.currency})", scale=alt.Scale(zero=False)),
                    color=alt.Color("Series:N"),
                    tooltip=["scraped_at:T", "Series:N", "Price:Q"],
                )
                .properties(height=360)
                .interactive()
            )
            if chosen_alerts:
                threshold_df = pd.DataFrame([{"target_price": chosen_alerts[0].target_price}])
                rule = (
                    alt.Chart(threshold_df)
                    .mark_rule(color="red", strokeDash=[6, 4], size=2)
                    .encode(y="target_price:Q")
                )
                chart = chart + rule
            st.altair_chart(chart, width="stretch")

            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Current Price", f"{chosen.currency} {chosen_summary.current_price:,.2f}")
            m2.metric("7-Day MA", f"{chosen.currency} {chosen_summary.ma_7d:,.2f}")
            m3.metric("30-Day MA", f"{chosen.currency} {chosen_summary.ma_30d:,.2f}")
            m4.metric("All-Time Low", f"{chosen.currency} {chosen_summary.all_time_low:,.2f}")
            m5.metric("Weekly Velocity", f"{chosen_summary.price_velocity_pct_per_week:+.2f}%/wk")

        st.subheader("Current Prices & Trend Table")
        table_df = pd.DataFrame(
            [
                {
                    "ID": s.product_id,
                    "Product": s.product_name,
                    "Site": s.site_name,
                    "Current": s.current_price,
                    "7d MA": s.ma_7d,
                    "30d MA": s.ma_30d,
                    "All-Time Low": s.all_time_low,
                    "All-Time High": s.all_time_high,
                    "Velocity (%/wk)": s.price_velocity_pct_per_week,
                    "Trend": s.trend_direction,
                    "At ATL": s.is_at_all_time_low,
                }
                for s in summaries
            ]
        )
        st.dataframe(table_df, width="stretch", hide_index=True)

        # CSV Export Button
        export_rows = repo.export_history_rows(
            site_name=None if selected_site == "All" else selected_site
        )
        csv_buffer = io.StringIO()
        pd.DataFrame(export_rows).to_csv(csv_buffer, index=False)
        st.download_button(
            label="Export Price History CSV",
            data=csv_buffer.getvalue(),
            file_name="webscrapepro_price_history.csv",
            mime="text/csv",
        )

        # Alerts Panel
        st.subheader("Alert Thresholds & Email Notifications")
        left_col, right_col = st.columns([1, 1.4])

        with left_col:
            with st.form("create_alert_form"):
                st.markdown("**Create New Price Alert**")
                alert_prod = st.selectbox("Product", list(product_labels.keys()), key="alert_prod")
                default_target = round((product_labels[alert_prod].price_history[-1].price * 0.95) if product_labels[alert_prod].price_history else 100.0, 2)
                target_val = st.number_input("Target Price", min_value=0.01, value=float(default_target), step=1.0)
                recipient = st.text_input("Recipient Email", value=settings.smtp.default_recipient or "alerts@webscrapepro.local")
                atl_flag = st.checkbox("Notify on new All-Time Low", value=True)
                submitted = st.form_submit_button("Save Alert")
                if submitted:
                    target_prod = product_labels[alert_prod]
                    repo.create_alert(
                        product_id=target_prod.id,
                        target_price=target_val,
                        recipient_email=recipient,
                        notify_on_all_time_low=atl_flag,
                    )
                    st.success(f"Alert saved for {target_prod.name} <= {target_val:.2f}")
                    st.rerun()

        with right_col:
            all_alerts = repo.list_alerts()
            if all_alerts:
                alert_df = pd.DataFrame(
                    [
                        {
                            "Alert ID": a.id,
                            "Product": a.product.name,
                            "Target Price": a.target_price,
                            "Recipient": a.recipient_email,
                            "Active": a.is_active,
                            "Last Triggered": a.last_triggered_at.isoformat() if a.last_triggered_at else "Never",
                        }
                        for a in all_alerts
                    ]
                )
                st.dataframe(alert_df, width="stretch", hide_index=True)

            if st.button("Evaluate Alerts & Generate Email Report"):
                notifier = EmailNotifier(settings.smtp, preview_dir=settings.reports_dir)
                alert_engine = AlertEngine(repo=repo, notifier=notifier)
                deliveries = alert_engine.evaluate_and_notify(respect_cooldown=False)
                if deliveries:
                    st.success(f"Processed {len(deliveries)} alert email(s) (status: {deliveries[0].status}).")
                else:
                    st.info("No active alert thresholds were crossed.")

            if all_alerts:
                manage_col1, manage_col2, manage_col3 = st.columns([2, 1, 1])
                alert_choices = {f"#{a.id} — {a.product.name} (${a.target_price:.2f})": a for a in all_alerts}
                selected_alert_label = manage_col1.selectbox(
                    "Manage Alert", list(alert_choices.keys()), label_visibility="collapsed"
                )
                chosen_alert = alert_choices[selected_alert_label]
                if manage_col2.button("Toggle Active", width="stretch"):
                    repo.update_alert(chosen_alert.id, is_active=not chosen_alert.is_active)
                    st.rerun()
                if manage_col3.button("Delete Alert", width="stretch"):
                    repo.delete_alert(chosen_alert.id)
                    st.rerun()

        # Per-Site Scheduler Configuration
        st.subheader("Site Schedules & Politeness Delays")
        site_list = repo.list_sites()
        if site_list:
            sched_df = pd.DataFrame(
                [
                    {
                        "Site": s.name,
                        "Adapter": s.adapter_name,
                        "Interval (min)": s.scrape_interval_minutes,
                        "Min Delay (s)": s.min_delay_seconds,
                        "Active": s.is_active,
                        "Last Scraped": s.last_scraped_at.isoformat() if s.last_scraped_at else "Never",
                    }
                    for s in site_list
                ]
            )
            st.dataframe(sched_df, width="stretch", hide_index=True)

            with st.form("site_schedule_form"):
                sc1, sc2, sc3, sc4 = st.columns([1.2, 1, 1, 1])
                site_names = [s.name for s in site_list]
                sel_site_name = sc1.selectbox("Site", site_names)
                sel_site_obj = next(s for s in site_list if s.name == sel_site_name)
                new_interval = sc2.number_input(
                    "Interval (minutes)", min_value=1, value=int(sel_site_obj.scrape_interval_minutes), step=5
                )
                new_delay = sc3.number_input(
                    "Min Delay (seconds)", min_value=1.0, value=float(sel_site_obj.min_delay_seconds), step=0.5
                )
                new_active = sc4.checkbox("Active", value=bool(sel_site_obj.is_active))
                if st.form_submit_button("Update Site Schedule"):
                    repo.update_site_schedule(
                        site_name=sel_site_name,
                        interval_minutes=int(new_interval),
                        min_delay_seconds=float(new_delay),
                        is_active=bool(new_active),
                    )
                    st.success(f"Updated schedule for {sel_site_name}.")
                    st.rerun()

        # Job & Notification Logs
        st.subheader("Recent Scheduler & Scrape Job Logs")
        job_logs = repo.list_job_logs(limit=15)
        if job_logs:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Job ID": j.job_id,
                            "Site": j.site.name if j.site else "All",
                            "Status": j.status,
                            "Attempted": j.products_attempted,
                            "Succeeded": j.products_succeeded,
                            "Failed": j.products_failed,
                            "Started At": j.started_at.isoformat(),
                        }
                        for j in job_logs
                    ]
                ),
                width="stretch",
                hide_index=True,
            )

    engine.dispose()


if __name__ == "__main__":
    main()
