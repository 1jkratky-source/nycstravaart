import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Bike Art | Generate Bicycle GPS Art",
  description: "Choose a start and a simple shape to generate a bicycle-navigable GPS art route."
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="antialiased">{children}</body>
    </html>
  );
}
