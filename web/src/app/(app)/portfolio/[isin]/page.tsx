import { Suspense } from "react";

import { HoldingView } from "@/components/portfolio";

export const metadata = { title: "Fund · FinPilot" };

async function Holding({ params }: { params: Promise<{ isin: string }> }) {
  const { isin } = await params;
  return <HoldingView isin={isin} />;
}

export default function HoldingPage({ params }: PageProps<"/portfolio/[isin]">) {
  return (
    <Suspense>
      <Holding params={params} />
    </Suspense>
  );
}
