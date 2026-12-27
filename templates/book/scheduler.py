"""One-cycle provider payout scheduling for WSGI-safe scheduled tasks."""
from datetime import datetime, timedelta


def process_due_event_payouts(now=None):
    """Initiate due payouts once; safe for a one-minute external scheduled task."""
    import templates.book.book as book_module

    stale_count = book_module.mark_stale_payouts_for_review()
    if stale_count:
        print(f'[Payout Scheduler] Moved {stale_count} unresolved payout(s) to manual review.')

    conn = book_module.get_book_db()
    try:
        bookings = [dict(row) for row in conn.execute('''
            SELECT * FROM bookings
            WHERE approval_status = 'approved'
              AND payout_status = 'scheduled_for_event'
              AND event_end_date IS NOT NULL
        ''').fetchall()]
    finally:
        conn.close()

    now = now or datetime.now(book_module.EVENT_TIMEZONE)
    if now.tzinfo is None:
        now = now.replace(tzinfo=book_module.EVENT_TIMEZONE)
    else:
        now = now.astimezone(book_module.EVENT_TIMEZONE)

    payout_window_end = timedelta(minutes=120)
    processed = 0
    for booking in bookings:
        event_end = book_module.get_event_end_datetime(booking)
        if not event_end:
            continue
        time_until_end = event_end - now
        if time_until_end <= payout_window_end:
            result, status_code = book_module.initiate_booking_payout(
                booking['id'], scheduled=True
            )
            processed += 1
            print(
                f'[Payout Scheduler] Booking {booking["id"]}: '
                f'{result.get("payout_status", result.get("message", status_code))}'
            )
    return processed