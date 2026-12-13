/**
 * The eleven languages Meera answers in, with the two landing-page sentences
 * written in each. One list, used three ways:
 *
 *  - the headline retypes itself through `headline`;
 *  - the language strip reads `native`, `pick` and `say`;
 *  - agent/make_language_clips.py reads this file's JSON and speaks every
 *    `say` line with that language's own Meera voice, into web/public/voices/.
 *
 * Order and codes mirror agent/voices.py, so a language added there is added
 * here with the same code. Odia is "od" to the voice model and "or" to HTML,
 * which is why `tag` is separate.
 */
import lines from './languages.json';

export type LanguageLine = {
  /** The agent's own language code. Also the clip's file name. */
  code: string;
  /** BCP-47, for the lang attribute, so the browser picks the right font. */
  tag: string;
  name: string;
  /** The language's name in its own script. */
  native: string;
  headline: string;
  say: string;
  /** The "Select a language" label above the strip, so it switches too. */
  pick: string;
};

export const LANGUAGE_LINES = lines as LanguageLine[];

export const ENGLISH: LanguageLine = LANGUAGE_LINES[0];

/** A spoken clip of that language's `say` line, or null if it was never generated. */
export function clipFor(code: string): string {
  return `/voices/${code}.mp3`;
}
