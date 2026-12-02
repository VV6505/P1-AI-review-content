import type { Metadata } from "next";
import { LandingPage } from "@/features/marketing/landing";

export const metadata: Metadata = {
  title: "Reviewlab — Creative with AI",
  description: "Biến đường link sản phẩm thành video review 9:16 và 16:9 trong một không gian tối giản.",
};

export default function Home() {
  return <LandingPage />;
}
