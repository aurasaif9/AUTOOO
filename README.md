# 👑 TRADER SAIF PREMIUM FUTURE SIGNAL BOT 💎

Python Telegram bot (`python-telegram-bot` v22) — Live Session, Future Signal Generator, Checker.
Main Menu, Signal History এবং Channel Setup এই বটে নেই।

## v8 e notun

- **Checker:** MTG mode er por **TODAY / YESTERDAY** bachte hoy, oi date er result check hoy. Result line e sudhu emoji:
  `✅` win, `✅¹` MTG 1 e win, `✅²` MTG 2 e win, `❌` loss, `⏳` pending. WIN / LOSS lekha nai.
- Signal, result, partial, future list r checker theke `CHANNEL : ...` line bad.
- Menu te JOIN CHANNEL er jaygay **SUPPORT** button (`SUPPORT_USERNAME`, default `@TRADER_SAIF`).
- **SELECT PAIRS:** Live Session r Future Signal e OTC / Real / Mixed er sathe 4th option — nijer pochonder pair tick kore DONE.
- **Plans:** Free (10 live signal, 7 future signal, 5 check / din), Starter 15$, Plus 30$, Infinity 60$.
  `/plans` e user sob plan dekhe, `/myplan` e ajker baki limit dekhe. Limit rat 00:00 (UTC+6) e reset hoy.
- **Payment:** user plan bache → payment method bache → number e taka pathay → **TRX ID** dey → order admin er kache jay →
  admin **APPROVE** dile plan active hoy (REJECT dile hoy na). Ek TRX ID duibar use kora jay na.
- **Admin Panel (`/admin`):** plan er dam / din / live, future, check limit set (U = unlimited), payment gateway add / delete
  (`NAME | NUMBER | NOTE`), pending order approve / reject, user list, kaw ke plan deya (`USER_ID PLAN DAYS`).
- **Future Signal:** notun filter — slot er sob theke notun 20% candle eo jodi chance er niche jay, sei signal bad.
- `.env` e **`ADMIN_IDS`** e nijer Telegram user ID dite hobe (na dile keu admin na, order approve hobe na).
  Age `ADMIN_IDS` dile sudhu tarai bot chalate parto — ekhon sobai chalate pare, plan limit er vitore.

## চালানোর নিয়ম

```bash
pip install -r requirements.txt
cp .env.example .env        # তারপর .env ফাইলে BOT_TOKEN বসান
python smoke_test.py        # অফলাইন টেস্ট (টোকেন/ইন্টারনেট লাগে না)
python bot.py
```

Termux: `pkg install python matplotlib -y` দিয়ে matplotlib/numpy ইনস্টল করে তারপর
`pip install "python-telegram-bot>=22.0,<23.0" httpx python-dotenv`।

বটকে আপনার চ্যানেলে **Admin (Post Messages)** করতে হবে।

## v6 এ নতুন

### ১. Join Channel + Verify
`/start` দিলে প্রথমে **JOIN CHANNEL 1**, **JOIN CHANNEL 2** এবং **✅ VERIFY** বাটন আসে।
দুইটা চ্যানেলে জয়েন করে VERIFY চাপলে বট Telegram থেকে মিলিয়ে দেখে; জয়েন থাকলে তবেই Main Menu খোলে।
জয়েন না করলে কোনো বাটন / কমান্ড কাজ করে না, আর কোন চ্যানেল বাকি সেটা দেখায়।

- চ্যানেল `.env` এর `REQUIRED_CHANNELS` এ (ডিফল্ট `@Extreme_mod,@TRADING_BY_SAIF`)।
- **বটকে দুইটা চ্যানেলেই Admin করতে হবে**, নইলে Telegram জয়েন চেক করতে দেয় না এবং কেউ ঢুকতে পারবে না।
- একবার verify হলে `VERIFY_TTL_SECONDS` (ডিফল্ট ১০ মিনিট) পরে আবার চেক হয় — চ্যানেল ছাড়লে মেনু বন্ধ।

### ২. Future Signal — NON MTG / MTG 1 / MTG 2
Start Time → End Time → Market → **MTG Mode**। ব্যাক-টেস্ট ঠিক ওই মোডের নিয়মে হয়:
NON MTG = শুধু এন্ট্রি ক্যান্ডেল, MTG 1 = এন্ট্রি বা পরের ক্যান্ডেল, MTG 2 = এন্ট্রি বা পরের দুই ক্যান্ডেল।
MTG তে এমনিতেই বেশি জেতে (৭৫% / ৮৭.৫%), তাই পাস করার বার ও বাড়ে (৬২% → ৮১% → ৯০.৫%) এবং
`FUTURE_MIN_ZSCORE` দিয়ে ভাগ্যের জোরে পাস করা স্লট বাদ যায়। সিগন্যালের মাঝে গ্যাপ কখনো MTG ধাপের চেয়ে কম হয় না।

### ৩. Checker — NON MTG / MTG 1 / MTG 2
আগে মোড বেছে নিন, তারপর লিস্ট পেস্ট করুন। রেজাল্ট: `WIN`, `MTG 1 WIN`, `MTG 2 WIN`, `LOSS`
(MTG ক্যান্ডেল এখনো বন্ধ না হলে `PENDING`, ডেটা না থাকলে `NO DATA`)।

### ৪. Live Session analysis (v9 — 80% নিয়ম)
Session শুরুতে ব্লক-বার animation দিয়ে প্রতিটি মার্কেটের **৩০০০ ক্যান্ডেল** নামানো হয়। তারপর ২৭টি
strategy (RSI, Bollinger, Stochastic, CCI, MACD, EMA trend/cross/pullback, engulfing, pin bar, inside bar,
3/4/5 ক্যান্ডেল reversal, support/resistance ইত্যাদি) পুরো history তে চালিয়ে বেছে নেওয়া MTG মোডে মেলানো হয়।
সিগন্যাল যায় শুধু তখন, যখন একটি strategy এখন fire করছে **এবং** সেই মার্কেটে history র পুরোনো ও নতুন —
দুই ভাগেই `MIN_WINRATE` (ডিফল্ট ৮০%) পাস করেছে। কোনোটি পাস না করলে সেই মিনিটে **কোনো সিগন্যাল যায় না**;
`LIVE_IDLE_NOTICE_MINUTES` মিনিট পরপর বট জানায় যে সে এখনো স্ক্যান করছে। ঘুমন্ত মার্কেট (বেশি doji) বাদ।
সিগন্যালে `STRATEGY` ও `BACK-TEST` লাইন দেখায়।

> ⚠️ কোনো analysis ই পরের ১ মিনিটের ক্যান্ডেল নিশ্চিত বলতে পারে না। আসল ডেটায় পরীক্ষায় ফল
> coin flip এর কাছাকাছি থাকে। MTG জেতার হার বাড়ায়, কিন্তু প্রতি ধাপে বাজির টাকাও বাড়ে।

## কমান্ড

| কমান্ড | কাজ |
|---|---|
| `/start` | Join + Verify, তারপর Main Menu |
| `/live` | Start Live Session wizard |
| `/future` | Future Signal Generator |
| `/checker` | পেস্ট করা সিগন্যাল চেক |
| `/stop` | চলমান Live Session বন্ধ |
| `/plans` | সব প্ল্যান + কেনা |
| `/myplan` | নিজের প্ল্যান ও আজকের বাকি লিমিট |
| `/admin` | Admin Panel (শুধু ADMIN_IDS) |

## Start Live Session Wizard (এই ক্রমে)

1. Bold Serif ফন্টে চ্যানেল ইউজারনেম চায় — `𝐓𝐑𝐀𝐃𝐄𝐑_𝐒𝐀𝐈𝐅`, `@channel`, `t.me/channel` বা `-100…` আইডি সবই চলে।
   বট ওই চ্যানেলে পোস্ট করতে পারে কি না এবং আপনি ওই চ্যানেলের admin কি না যাচাই করে।
2. Market Mode: OTC Only / Real Market / Mixed Market
3. MTG Mode: Non MTG / MTG 1 / MTG 2
4. ওই চ্যানেলেই সেশন শুরু হয়।

## Next-Minute Prediction

প্রতি চক্রে বট চলতি মিনিটের ভেতরে (ডিফল্ট ৩০ সেকেন্ডে) নির্বাচিত মোডের সব মার্কেট স্ক্যান করে,
সবচেয়ে শক্তিশালী মার্কেটটি বেছে নেয় এবং **ঠিক পরের মিনিটের (UTC+6)** এন্ট্রি প্রেডিকশন চ্যানেলে পাঠায়।
স্ক্যান শেষ হতে হতে মিনিট পার হয়ে গেলে সেই প্রেডিকশন বাতিল হয়।

## Result ও MTG নিয়ম

- **Non MTG:** শুধু মেইন ক্যান্ডেল — জিতলে WIN, নইলে LOSS।
- **MTG 1:** মেইন হারলে ২য় ক্যান্ডেল চেক — জিতলে MTG 1 WIN, নইলে LOSS।
- **MTG 2:** মেইন হারলে ২য়, সেটাও হারলে ৩য় ক্যান্ডেল চেক — জিতলে MTG 1 WIN / MTG 2 WIN, নইলে LOSS।
- Doji (open = close) ক্যান্ডেল জয় হিসেবে ধরা হয় না।
- ক্যান্ডেল ডেটা না পেলে রেজাল্ট বানিয়ে দেওয়া হয় না; আপনাকে ইনবক্সে জানানো হয়।
- রেজাল্ট সবসময় **চার্ট ইমেজ (send_photo) + ক্যাপশন** একসাথে যায়, MTG ধাপসহ।
- ডুপ্লিকেট ঠেকাতে প্রতিটি সিগন্যাল ও রেজাল্ট পাঠানোর আগে SQLite-এ `claim_event` (`results.db`) দিয়ে claim করা হয়।

## Future Signal Generator

শুরু ও শেষ সময় (HH:MM, UTC+6) এবং মার্কেট মোড নেয়। প্রতিটি মার্কেটের শেষ ৬০ ক্যান্ডেলে walk-forward
back-test চালায়; যেগুলো পাস করে শুধু সেগুলো দিয়ে এই ফরম্যাটে তালিকা আপনার চ্যাটে পাঠায়:

```text
⚡️ 𝐓𝐑𝐀𝐃𝐄𝐑 𝐒𝐀𝐈𝐅 𝐅𝐔𝐓𝐔𝐑𝐄 𝐒𝐈𝐆𝐍𝐀𝐋 ⚡️
▎🗓️ DATE : YYYY-MM-DD (UTC+6)
▎🫯 MODE : OTC/REAL MARKET
▎⌛️ TIMEFRAME : M1
▎✅ BACK-TESTED ✔

▎M1 <PAIR>  <HH:MM> <BUY|SELL>

▎📊 TOTAL SIGNALS : N
⚡️ 𝐏𝐎𝐖𝐄𝐑𝐄𝐃 𝐁𝐘 𝐓𝐑𝐀𝐃𝐄𝐑 𝐒𝐀𝐈𝐅 ⚡️
```

MODE লাইন: OTC Only → `OTC MARKET`, Real → `REAL MARKET`, Mixed → `OTC/REAL MARKET`।

## স্টাইল (নতুন)

- বটের **সব মেসেজ Bold** এবং মূল লেখা **Block Quote** বারের ভেতরে থাকে (Welcome, Wizard, Live Signal, Result, Future Signal, Checker, Error)।
- Inline বাটনগুলো Telegram-এর নতুন **রঙিন বাটন** (Bot API `style`): সবুজ = `success`, নীল = `primary`, লাল = `danger`।
  রঙ দেখতে Telegram অ্যাপ আপডেট থাকতে হবে; পুরোনো অ্যাপে বাটন সাধারণ রঙে দেখাবে, কাজ একই থাকবে।
- `.env`-এ `SUPPORT_USERNAME=@আপনার_আইডি` দিলে সেই নাম Welcome মেসেজ ও **SUPPORT** বাটনে দেখায় (ডিফল্ট `@TRADER_SAIF`)।

## সেটিংস (.env)

`BOT_TOKEN`, `SUPPORT_USERNAME`, `ADMIN_IDS` (কমা দিয়ে অ্যাডমিনের ইউজার আইডি — Admin Panel এর জন্য),
`MIN_WINRATE`, `LIVE_CANDLE_COUNT`, `LIVE_MIN_SAMPLES`, `MIN_PAYOUT`, `SCAN_SECOND`, `RESULT_DELAY_SECONDS`, `FUTURE_GAP_MINUTES` — `.env.example` দেখুন।

## সতর্কতা

সিগন্যাল টেকনিক্যাল অ্যানালাইসিসের অনুমান মাত্র; লাভের নিশ্চয়তা বা আর্থিক পরামর্শ নয়।

## Future Signal — strict deep back-test

- প্রতিটি মার্কেটের ৩০০০ ক্যান্ডেল নামিয়ে বিশ্লেষণ করা হয়; শুধু `MIN_PAYOUT` (৮০%) বা তার বেশি পে-আউটের মার্কেট নেওয়া হয়।
- ডেটা দুই ভাগে (পুরোনো + নতুন) টেস্ট হয়; একটি টাইম-স্লট দুই ভাগেই `MIN_WINRATE`% (ডিফল্ট ৮০) পাস করলে এবং EMA 50/200 ট্রেন্ডের বিপক্ষে না গেলে তবেই সিগন্যাল হয়।
- প্রতি মিনিটে সিগন্যাল আসে না — দেওয়া সময়ের ভেতরে শুধু পাস করা কয়েকটি। কিছু পাস না করলে বট সেটাই জানায়।
- সেটিংস: `FUTURE_CANDLE_COUNT`, `MIN_WINRATE`, `FUTURE_MIN_SAMPLES`, `FUTURE_MAX_SIGNALS`, `FUTURE_GAP_MINUTES`।
- ব্যাক-টেস্ট অতীতের হিসাব; ভবিষ্যতের ফলাফলের নিশ্চয়তা নয়।

## Live Session — Send Partial

MTG বাছাইয়ের পরে বট জিজ্ঞেস করে: প্রতি ১০ মিনিট / ২০ মিনিট / ৩০ মিনিট / ১ ঘণ্টা / বন্ধ। ওই সময়ের সব সিগন্যালের রেজাল্ট (WIN, MTG WIN, LOSS, accuracy) এক মেসেজে চ্যানেলে যায়।


## Render e chalano

- Build Command: `pip install -r requirements.txt`
- Start Command: `python bot.py`
- Environment e `BOT_TOKEN` dao. `.env` file GitHub e upload koro na.
- Render nijei `PORT` dey; bot oi port e ekta chhoto page khole, tai Web Service "Live" hoy.
- Free plan e bot ghumiye na porar jonno service er link ta UptimeRobot e 5 minute por por ping korao.
