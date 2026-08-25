import type { ButtonHTMLAttributes, ReactNode } from "react";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> &
  Readonly<{
    children: ReactNode;
    tone?: "primary" | "quiet";
  }>;

export function Button({ children, className, tone = "primary", ...props }: ButtonProps) {
  const classes = ["button", `button--${tone}`, className].filter(Boolean).join(" ");
  return (
    <button className={classes} {...props}>
      {children}
    </button>
  );
}
