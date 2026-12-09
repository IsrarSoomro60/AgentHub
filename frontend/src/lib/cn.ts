import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/** Joins class names and lets later Tailwind classes win over earlier ones (e.g. a caller's `w-full` over a default). */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
