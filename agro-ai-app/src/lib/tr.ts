import { KN } from "./kn";

/** Screen text in the chosen language. {n} in the text is replaced by value. Other languages fall back to English. */
export function tr(english: string, value?: string | number | null): string {
  const kannada = (localStorage.getItem("agroai_lang") || "kn").toLowerCase().startsWith("kn");
  const text = (kannada && KN[english]) || english;
  return value === undefined ? text : text.replace("{n}", String(value ?? ""));
}
