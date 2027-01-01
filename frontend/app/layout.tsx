import type { Metadata } from "next";
import localFont from "next/font/local";
import { AuthCacheReset } from "@/components/layout/AuthCacheReset";
import "./globals.css";

// Stored in the repo: next/font/google downloads them on every build, which fails at random
const dmSans = localFont({
  src: "./fonts/DMSans.woff2",
  variable: "--font-dm-sans",
  weight: "300 600",
});

const jetbrainsMono = localFont({
  src: "./fonts/JetBrainsMono.woff2",
  variable: "--font-jetbrains-mono",
  weight: "400 500",
  adjustFontFallback: false, // the adjusted fallback is Arial, which isn't monospace
});

export const metadata: Metadata = {
  title: "Kancil Capital — Portfolio Manager",
  description: "Research terminal for Kancil Capital student investment fund",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${dmSans.variable} ${jetbrainsMono.variable} h-full`}>
      <body className="min-h-full antialiased">
        <AuthCacheReset />
        {children}
      </body>
    </html>
  );
}
