// EngageX · WorkBox: its own page (it began as a tab of ChatPilot).
import React from 'react';
import { PageBanner } from '@/components/ui/PageKit';
import WorkBox from '@/components/engagex/WorkBox';

export default function EngageXWorkBox() {
  return (
    <div className="w-full min-w-0 space-y-5 pb-24">
      <PageBanner eyebrow="EngageX"
        title={<img src="/workbox-logo-white.png" alt="WorkBox" width="410" height="96" className="inline-block h-10 w-auto align-middle tablet:h-12" />}
        subtitle="Add tasks, to-dos and leads by sending a message to your own WhatsApp number." />
      <WorkBox />
    </div>
  );
}
