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
  /** Text next to the mark in the header. Never a real bank's logo or name styled as one. */
  wordmark: string;
  pill: string;
  /** A notice shown above everything, on every screen. Used when a real bank is named. */
  banner: string | null;
  title: string;
  description: string;
  noindex: boolean;
  product: string;
  headline: string;
  intro: string;
  languages: string;
  cardsHeading: string;
  /** Printed on the suggested-card visual. */
  cardLabel: string;
  disclaimer: string;
  cards: { name: string; line: string; fee: string }[];
  youCanAsk: string[];
};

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
    advisor: 'Meera',
    wordmark: 'Sample Bank',
    pill: 'Demo · fictional bank',
    banner: null,
    title: 'Sample Bank Credit Cards · talk to Meera',
    description:
      'Find the right credit card in two minutes with Meera, our AI card advisor. Demo with a fictional bank.',
    noindex: false,
    product: 'Credit Cards',
    headline: 'Find the right credit card in two minutes.',
    intro:
      'Talk to Meera, our AI card advisor. Tell her what you need, or ask about any card. She will suggest one, explain its fees, rewards and eligibility, and answer your questions.',
    languages: 'She speaks English, हिंदी and nine more Indian languages, including தமிழ், తెలుగు, বাংলা and मराठी.',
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
  },

  // A concept for a real bank. Everything about it says so: no logo, no bank colours, a
  // standing notice, a spoken disclosure, and search engines are asked not to index it.
  hdfc_concept: {
    bank: 'HDFC Bank',
    advisor: 'Meera',
    wordmark: 'AI Card Advisor',
    pill: 'Concept demo · not affiliated with HDFC Bank',
    banner:
      'Independent concept demo for HDFC Bank credit cards. It is not run by, affiliated with or endorsed by HDFC Bank. Card details are sample data from the bank’s public pages as of 13 December 2026 and may be out of date. No real application is created.',
    title: 'AI card advisor · concept demo for HDFC Bank credit cards',
    description:
      'An independent concept demo of a voice AI credit card advisor. Not affiliated with HDFC Bank. Sample data.',
    noindex: true,
    product: 'HDFC Bank credit cards · concept demo',
    headline: 'Find the right credit card in two minutes.',
    intro:
      'Talk to Meera, an AI card advisor. Tell her what you need, or ask about any card. She will suggest one, explain its fees, rewards and eligibility, and answer your questions.',
    languages: 'She speaks English, हिंदी and nine more Indian languages, including தமிழ், తెలుగు, বাংলা and मराठी.',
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
  },
};

export const TENANT = process.env.NEXT_PUBLIC_TENANT ?? 'sample_bank';
export const BRAND: Brand = BRANDS[TENANT] ?? BRANDS.sample_bank;
export const CARDS = BRAND.cards;
