import { WhatIfCard } from "@/components/what-if";
import { PageHeader } from "@/components/ui";

export const metadata = { title: "What-if · FinPilot" };

export default function WhatIfPage() {
  return (
    <div className="rise flex flex-col gap-6">
      <PageHeader
        title="What-if simulator"
        subtitle="See how a decision could play out over the years. Change any assumption and the projection updates instantly. Or ask in chat: “prepay 2 lakh or put it in SIPs?”"
      />
      <WhatIfCard editableLoan />
    </div>
  );
}
