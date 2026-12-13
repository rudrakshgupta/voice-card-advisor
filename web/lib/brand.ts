/**
 * Everything on the customer page that names a bank lives here, one entry per
 * bank. NEXT_PUBLIC_TENANT picks the entry and must match TENANT on the agent,
 * which reads the same bank's cards and wording from agent/tenants/<name>/.
 *
 * The card lines mirror that bank's cards.json. They are display copy only: the
 * agent never reads this file.
 */

type Brand = {
  bank: string;
  advisor: string;
  /** The advisor product's own name, next to the mark. Never a real bank's logo or name styled as one. */
  wordmark: string;
  /** One line under the wordmark, saying what the product is. */
  wordmarkNote: string;
  pill: string;
  /** A notice shown above everything, on every screen. Used when a real bank is named. */
  banner: string | null;
  title: string;
  description: string;
  noindex: boolean;
  /** Three or four things a caller can ask about, under "Ask <advisor> about". */
  asks: string[];
  cardsHeading: string;
  /** Printed on the suggested-card visual. */
  cardLabel: string;
  disclaimer: string;
  cards: { name: string; line: string; fee: string }[];
  youCanAsk: string[];
  /** A short made-up exchange shown on the landing page, so a visitor sees what a call is like. */
  preview: { who: 'you' | 'advisor'; text: string }[];
};

/** What a caller can do, with things to say. One group per kind of conversation the agent handles. */
export const THINGS_TO_SAY: { title: string; note: string; lines: string[] }[] = [
  {
    title: 'Find a card',
    note: 'Start from what you need or what you already have.',
    lines: ['I want to upgrade my card', 'मुझे fuel के लिए card चाहिए', 'எனக்கு travel card வேண்டும்'],
  },
  {
    title: 'Understand it',
    note: 'Fees, rewards and who can get it, in plain words.',
    lines: ['What does it cost?', 'Am I eligible?', 'What do I get with it?'],
  },
  {
    title: 'Raise a doubt',
    note: 'Push back. You will get a straight answer.',
    lines: ['The annual fee is too high', 'Will applying hurt my CIBIL score?', 'I already have two cards'],
  },
  {
    title: 'Take it forward',
    note: 'Apply now, or have a person call you.',
    lines: ['Start my application', 'Call me back tomorrow evening', 'What documents do I need?'],
  },
];

/** The product's own name: a sarathi is the charioteer who guides and counsels the rider. */
const WORDMARK = 'Sarathi';
const WORDMARK_NOTE = 'AI card advisor';

const ASKS = [
  'The one card that fits what you actually spend on',
  'What it costs: joining fee, annual fee, and the spend that waives it',
  'Whether you qualify, and what you need to apply',
  'Starting an application, or booking a call back',
];

const YOU_CAN_ASK = [
  'I travel a lot for work',
  'What are the fees?',
  'Am I eligible?',
  'Will applying hurt my CIBIL score?',
  'मुझे fuel के लिए card चाहिए',
  'எனக்கு travel card வேண்டும்',
  'আমার একটা cashback card চাই',
  'Call me back tomorrow evening',
];

const BRANDS: Record<string, Brand> = {
  // A made-up bank. Safe to show anyone.
  sample_bank: {
    bank: 'Sample Bank',
    advisor: 'Sarathi',
    wordmark: WORDMARK,
    wordmarkNote: WORDMARK_NOTE,
    pill: 'Demo · fictional bank',
    banner: null,
    title: 'Sarathi · AI card advisor · Sample Bank credit cards',
    description:
      'Find the right credit card by talking to Sarathi, our AI card advisor. Demo with a fictional bank.',
    noindex: false,
    asks: ASKS,
    cardsHeading: 'Our cards',
    cardLabel: 'Sample Bank',
    disclaimer:
      'This is a demonstration. Sample Bank and its cards are fictional. Please use a made-up name and phone number, and do not share real personal or financial details.',
    cards: [
      { name: 'Sample Zero', line: '1.5% cashback online, 1% everywhere else', fee: 'Lifetime free' },
      {
        name: 'Sample Drive',
        line: '5% back on fuel, 2% on groceries and bills',
        fee: '₹499 a year, waived on ₹60,000 spend',
      },
      {
        name: 'Sample Spark',
        line: '5% cashback on shopping, food delivery and movies',
        fee: '₹999 a year, waived on ₹1,20,000 spend',
      },
      {
        name: 'Sample Voyage',
        line: '5 miles per ₹100 on travel, plus lounge access',
        fee: '₹2,999 a year, waived on ₹4,00,000 spend',
      },
      {
        name: 'Sample Secure',
        line: 'Against a fixed deposit, to build your credit score',
        fee: 'Lifetime free',
      },
    ],
    youCanAsk: YOU_CAN_ASK,
    preview: [
      { who: 'you', text: 'I have had my card for eight years. I want to upgrade it.' },
      {
        who: 'advisor',
        text: 'A step up would be Sample Voyage: 5 miles per ₹100 on flights and hotels. It costs ₹2,999 plus GST to join and ₹2,999 plus GST a year. What do you earn a month?',
      },
      { who: 'you', text: 'हिंदी में बात कीजिए।' },
      { who: 'advisor', text: 'जी, बिल्कुल। आपकी monthly income कितनी है?' },
    ],
  },

  // A concept for a real bank, in its colours and with its mark. Everything else says so: a
  // standing notice, a spoken disclosure, and search engines are asked not to index it.
  hdfc_concept: {
    bank: 'HDFC Bank',
    advisor: 'Sarathi',
    wordmark: WORDMARK,
    wordmarkNote: WORDMARK_NOTE,
    pill: 'Concept demo · not affiliated with HDFC Bank',
    banner:
      'Independent concept demo. Not run by, affiliated with or endorsed by HDFC Bank. Card details are sample data from the bank’s public pages (13 December 2026) and may be out of date. No real application is created.',
    title: 'Sarathi · AI card advisor · concept demo for HDFC Bank credit cards',
    description:
      'An independent concept demo of a voice AI credit card advisor. Not affiliated with HDFC Bank. Sample data.',
    noindex: true,
    asks: ASKS,
    cardsHeading: 'Cards covered in this demo',
    cardLabel: 'Concept demo · sample data',
    disclaimer:
      'Independent concept demo, not affiliated with HDFC Bank. Card details are sample data from public pages on hdfc.bank.in as of 13 December 2026; confirm current terms there. Please use a made-up name and phone number, and do not share real personal or financial details.',
    cards: [
      {
        name: 'Millennia Credit Card',
        line: '5% cashback on popular online brands, 1% on other spends',
        fee: '₹1,000 a year, waived on ₹1,00,000 spend',
      },
      {
        name: 'Swiggy Ornge HDFC Bank Credit Card',
        line: '5% cashback on Swiggy and select online merchants',
        fee: '₹500 a year, waived on ₹1,50,000 spend',
      },
      {
        name: 'IndianOil HDFC Bank Credit Card',
        line: '5% Fuel Points on fuel, groceries and bills',
        fee: '₹500 a year, waived on ₹50,000 spend',
      },
      {
        name: 'Regalia Gold Credit Card',
        line: 'Lounge access in India and abroad, 2% forex markup',
        fee: '₹2,500 a year, waived on ₹4,00,000 spend',
      },
      {
        name: 'MoneyBack+ Credit Card',
        line: '10X CashPoints on everyday brands',
        fee: '₹500 a year, waived on ₹50,000 spend',
      },
      {
        name: 'Credit Card Against Fixed Deposit',
        line: 'No income proof; the limit is 90% of the deposit',
        fee: 'Fee depends on the variant',
      },
    ],
    youCanAsk: YOU_CAN_ASK,
    preview: [
      { who: 'you', text: 'I have had my card for eight years. I want to upgrade it.' },
      {
        who: 'advisor',
        text: 'A step up would be the Regalia Gold Credit Card: lounge access in India and abroad. It costs ₹2,500 plus GST to join and ₹2,500 plus GST a year. What do you earn a month?',
      },
      { who: 'you', text: 'हिंदी में बात कीजिए।' },
      { who: 'advisor', text: 'जी, बिल्कुल। आपकी monthly income कितनी है?' },
    ],
  },
};

export const TENANT = process.env.NEXT_PUBLIC_TENANT ?? 'sample_bank';
export const BRAND: Brand = BRANDS[TENANT] ?? BRANDS.sample_bank;
export const CARDS = BRAND.cards;
