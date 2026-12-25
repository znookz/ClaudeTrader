# ClaudeTrader

ทีม Agent สำหรับวิเคราะห์และเฝ้าตลาดทอง (XAUUSD) บน MT5 **บัญชี demo เท่านั้น** กฎของทีมอยู่ใน [CLAUDE.md](CLAUDE.md)

## ทีม 9 ตำแหน่ง
lead-trader, data-engineer, technical-analyst, news-macro-analyst, strategy-developer, backtester, risk-manager, execution-engineer, journal-reporter (รายละเอียดใน `.claude/agents/` และ `.claude/skills/`)

## สถานะปัจจุบัน (20 ธ.ค. 2026): โหมดเฝ้าตลาด
ทดสอบกลยุทธ์ไป 11 รูปแบบบนทองแล้ว ไม่มีตัวไหนผ่านเกณฑ์หรือชนะการเข้าไม้แบบสุ่มได้อย่างน่าเชื่อถือ (รายละเอียดใน `llm-docs/lessons.md` และ `strategies/*/spec.md`) จึงหยุดหากลยุทธ์ชั่วคราว ใช้ระบบเป็นเครื่องมือเฝ้าตลาดและ briefing รายวัน และเก็บบัญชี demo ไว้เรียนรู้ ไม่ส่ง order จนกว่าจะมีสมมติฐานหรือข้อมูลที่ดีกว่า ตอนที่ถึงเวลากลับมาหากลยุทธ์ ข้อจำกัดหลักคือทุน $1,000 (stop ทองกว้างได้ไม่เกิน ~$9.8 ต้นทุนต่อไม้จึงสูง) และข้อมูล M15 ที่มีแค่ ~2 ปี

เริ่มวันทำการ: `.venv\Scripts\python.exe -m tools.data.update` แล้ว `.venv\Scripts\python.exe -m tools.briefing.daily` (ไม่ใส่ `--strategy` = โหมดเฝ้าตลาด) อ่านผลที่ `journal/briefings/`

## คำสั่งที่ใช้บ่อย (รันที่โฟลเดอร์โปรเจกต์)
| ทำอะไร | คำสั่ง |
|---|---|
| ดึง/อัปเดตข้อมูลจาก MT5 | `.venv\Scripts\python.exe -m tools.data.update` |
| ปฏิทินข่าว (ต้องมี FRED key) | `.venv\Scripts\python.exe -m tools.news.event_calendar` |
| Briefing รายวัน (ไม่ส่ง order) | `.venv\Scripts\python.exe -m tools.briefing.daily` |
| Backtest (ไม่แตะ holdout) | `.venv\Scripts\python.exe -m tools.backtest.run donchian_trend XAUUSDm` |
| รายงานรายวัน | `.venv\Scripts\python.exe -m tools.report.daily <trades.csv> --date YYYY-MM-DD` |
| สรุปไม้ที่เทรดเอง (อ่านอย่างเดียว) | `.venv\Scripts\python.exe -m tools.manual_journal` |
| เฝ้าไม้ที่เทรดเอง เตือนเมื่อเสี่ยงเกินเพดาน และถามเหตุผลเข้าไม้ | `.venv\Scripts\python.exe -m tools.manual_journal --watch` |
| จดเหตุผลของไม้ที่ยังไม่มี | `.venv\Scripts\python.exe -m tools.manual_journal --notes` |
| Bot dry-run หนึ่งรอบ | `.venv\Scripts\python.exe -m tools.execution.bot --once` |
| เทสต์ทั้งหมด | `.venv\Scripts\python.exe -W error -m unittest discover -s tests -t .` |

หยุด Bot ทันที: สร้างไฟล์ `journal/HALT`

## ต้องทำเอง (ฉันทำแทนไม่ได้)
- ~~สมัคร FRED API key~~ ทำแล้ว (ปฏิทินข่าวและ macro ทำงานแล้ว) แต่ต้องอัปเดตรายการวัน FOMC/NFP/CPI ล่วงหน้าใน `config/events.toml` เป็นระยะ (ดู skill `event-calendar`)
- ทุนเริ่มต้นตั้งไว้ $1,000 ซึ่ง **เทรดทอง (`XAUUSDm`) ไม่ได้** ตามกฎความเสี่ยง (lot ขั้นต่ำเสี่ยง ~9% ของบัญชี) ต้องตัดสินใจเรื่องสัญลักษณ์หลักและ % ความเสี่ยงก่อน (ดู `llm-docs/lessons.md`)
- ตัดสินใจค่า limit ใน [config/risk.toml](config/risk.toml) (ตอนนี้เป็นค่าที่เสนอไว้)
- เปลี่ยนเป็น live: ทำได้เฉพาะคุณเอง ไม่อยู่ในขอบเขตของทีม
