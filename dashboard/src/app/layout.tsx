import { ClerkProvider } from '@clerk/nextjs';
import type { Metadata } from 'next';
import { Inter, JetBrains_Mono, Noto_Sans_Ethiopic, Noto_Serif_Ethiopic, Source_Serif_4 } from 'next/font/google';
import { NextIntlClientProvider } from 'next-intl';
import { getLocale, getMessages } from 'next-intl/server';
import './globals.css';

export const dynamic = 'force-dynamic';

/* App faces — "The Annotated Textbook":
   UI sans (Inter), reading/display serif (Source Serif 4), and a mono used only
   for formulas and data (JetBrains Mono). Each Latin face has an Ethiopic
   counterpart (Noto Sans / Noto Serif Ethiopic) because none of the Latin faces
   carries fidel. The marketing faces (Anton, Space Grotesk, Space Mono) are
   loaded by (marketing)/fonts.ts and only on marketing routes. */
const inter = Inter({
  subsets: ['latin'],
  variable: '--font-inter',
  display: 'swap',
});

const sourceSerif = Source_Serif_4({
  subsets: ['latin'],
  variable: '--font-serif',
  display: 'swap',
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ['latin'],
  variable: '--font-jbmono',
  display: 'swap',
});

const notoSansEthiopic = Noto_Sans_Ethiopic({
  subsets: ['ethiopic'],
  variable: '--font-ethiopic',
  display: 'swap',
});

const notoSerifEthiopic = Noto_Serif_Ethiopic({
  subsets: ['ethiopic'],
  variable: '--font-ethiopic-serif',
  display: 'swap',
});

export const metadata: Metadata = {
  title: 'EthioSci',
  description: 'Personalized Science Tutoring for Ethiopian Grades 7-12',
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const locale = await getLocale();
  const messages = await getMessages();

  return (
    <html
      lang={locale}
      className={`${inter.variable} ${sourceSerif.variable} ${jetbrainsMono.variable} ${notoSansEthiopic.variable} ${notoSerifEthiopic.variable}`}
    >
      <body className="bg-v2-bg text-v2-text-primary font-sans">
        <ClerkProvider>
          <NextIntlClientProvider locale={locale} messages={messages}>
          {children}
          </NextIntlClientProvider>
        </ClerkProvider>
      </body>
    </html>
  );
}
