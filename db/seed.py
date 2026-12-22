"""Replace everything with fictional demo requests. Usage: python -m db.seed"""
from app import inbox
from app.db import pool, tx
from app.settings import is_production

DEMO = [  # channel, customer, chat, columns, steps
    ("whatsapp", "15550100001", [("customer", "Hi, the kitchen tap won't stop dripping. 12 Oak Street, Tuesday morning is best."),
                                 ("ai", "Thank you. Staff will review your request and reply with a quote.")],
     {"category": "plumbing", "address": "12 Oak Street", "details": "Kitchen tap drips constantly", "preferred_time": "Tuesday morning"}, []),
    ("web", "demo-visitor-1", [("customer", "Máy giặt nhà tôi không vắt được, địa chỉ 33 Phan Chu Trinh"),
                               ("ai", "Bạn muốn thợ đến vào ngày giờ nào?"), ("customer", "Sáng thứ Bảy nhé"),
                               ("ai", "Cảm ơn bạn. Nhân viên sẽ xem yêu cầu và gửi báo giá.")],
     {"category": "appliance", "address": "33 Phan Chu Trinh", "details": "Máy giặt không vắt được", "preferred_time": "Sáng thứ Bảy"},
     [("quoted", {"quote_cents": 4500})]),
    ("sms", "+15550100002", [("customer", "Two interior doors scrape the floor. 7 Birch Lane, Friday."),
                             ("ai", "Thank you. Staff will review your request and reply with a quote.")],
     {"category": "carpentry", "address": "7 Birch Lane", "details": "Two interior doors scrape the floor", "preferred_time": "Friday"},
     [("quoted", {"quote_cents": 18000}), ("approved", {}), ("contractor_accepted", {"contractor": "Rosa Lindqvist"})]),
]


def main() -> None:
    if is_production():
        raise SystemExit("Refusing to wipe a production database.")
    with tx("demo data") as conn:
        conn.execute("truncate requests, messages, outbox, audit_log, attachments restart identity cascade")
        for channel, ref, chat, columns, steps in DEMO:
            rid = conn.execute(
                "insert into requests (channel, customer_ref, viewer_key, category, address, details, preferred_time) "
                "values (%s, %s, %s, %s, %s, %s, %s) returning id", (channel, ref, ref, *columns.values())).fetchone()["id"]
            for sender, body in chat:
                conn.execute("insert into messages (request_id, sender, body, processed_at) values (%s, %s, %s, now())",
                             (rid, sender, body))
            for status, extra in steps:
                sets = "".join(f", {k} = %s" for k in extra)
                conn.execute(f"update requests set status = %s{sets} where id = %s", (status, *extra.values(), rid))
    inbox.receive("web", "demo-visitor-2", "seed-gas", "I smell gas near the stove at 5 Pine Court")
    print("4 demo requests created")
    pool().close()


if __name__ == "__main__":
    main()
