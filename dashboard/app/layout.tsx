import type { Metadata } from "next";
import { Archivo } from "next/font/google";
import "./globals.css";

const archivo = Archivo({ subsets: ["latin", "vietnamese"], axes: ["wdth"], variable: "--font" });

export const metadata: Metadata = {
  title: "Patchwork Home Repair (demo)",
  description: "A personal demo: an AI collects repair requests, and only staff can confirm them.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={archivo.variable}>
      <body>{children}</body>
    </html>
  );
}
