const TONES = {
  accent: "border-accent text-accent",
  bull: "border-bull text-bull",
  bear: "border-bear text-bear",
  gold: "border-gold text-gold",
  success: "border-success text-success",
  danger: "border-danger text-danger",
  warning: "border-warning text-warning",
} as const;

export function Stamp({
  text,
  tone = "accent",
}: {
  text: string;
  tone?: keyof typeof TONES;
}) {
  return (
    <span
      className={`inline-block rotate-[-2deg] border-2 px-2 py-0.5 font-display text-[12px] tracking-widest ${TONES[tone]}`}
    >
      {text}
    </span>
  );
}
