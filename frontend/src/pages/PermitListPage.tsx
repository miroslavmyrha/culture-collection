import { getRouteApi } from '@tanstack/react-router'
import { PageTitle, Typography } from '@/components/ui'
import { LabGate } from '@/features/labs/components/LabGate'
import { PermitList } from '@/features/permits/components/PermitList'
import { GmoAuthorisations } from '@/features/permits/components/GmoAuthorisations'
import { HealthNotices } from '@/features/permits/components/HealthNotices'
import { QuarantineEndNotices } from '@/features/permits/components/QuarantineEndNotices'
import { Designations, RatNotices } from '@/features/permits/components/RatNotices'
import { canSeePermits } from '@/lib/roles'

const route = getRouteApi('/_authenticated/labs/$labId/permits')

export function PermitListPage() {
  const { labId } = route.useParams()
  return (
    <section>
      <LabGate labId={labId}>
        {(lab) => (
          <>
            <PageTitle>{`Permits of ${lab.name}`}</PageTitle>
            <Typography component="h1" variant="h4" gutterBottom sx={{ overflowWrap: 'anywhere' }}>
              Permits of {lab.name}
            </Typography>
            {canSeePermits(lab.my_role) ? (
              <>
                <Typography sx={{ mb: 2 }}>
                  The permits the lab holds for regulated strains, and when each one stops being valid. A strain with such a restriction is accepted only while
                  the lab holds a valid permit of its kind. This list is read only: staff record a permit and its end in the Django admin.
                </Typography>
                <PermitList labId={labId} />
                <Typography component="h2" variant="h5" sx={{ mt: 4, mb: 1 }}>
                  Notices of RAT to SÚJB
                </Typography>
                <Typography sx={{ mb: 2 }}>
                  A lab notifies SÚJB 14 days before it first handles a risky agent (RAT), for the workplace where it handles it. A RAT is accepted, grown and
                  preserved only 14 days after the notice that names it reached SÚJB, that day not counted: delivered on 1 December, handled from 15 December.
                </Typography>
                <RatNotices labId={labId} />
                <Typography component="h2" variant="h5" sx={{ mt: 4, mb: 1 }}>
                  Notices to the public health authority
                </Typography>
                <Typography sx={{ mb: 2 }}>
                  A lab notifies the regional public health authority at least 30 days before it first uses agents of risk groups 2 to 4, for the workplace (act
                  258/2000 Sb., § 41(1)). A strain of such a group is accepted, grown and preserved only 30 days after the notice that covers its group reached
                  the authority, that day not counted: delivered on 1 December, used from 31 December.
                </Typography>
                <HealthNotices labId={labId} />
                <Typography component="h2" variant="h5" sx={{ mt: 4, mb: 1 }}>
                  Reference or diagnostic workplaces
                </Typography>
                <Typography sx={{ mb: 2 }}>
                  A workplace designated a reference or diagnostic laboratory holds a culture from a diagnostic sample without a notice for less than 30 days
                  from its receipt; after them it is destroyed, shipped or notified.
                </Typography>
                <Designations labId={labId} />
                <Typography component="h2" variant="h5" sx={{ mt: 4, mb: 1 }}>
                  Contained use of GMOs
                </Typography>
                <Typography sx={{ mb: 2 }}>
                  A lab uses a GMO only under its authorisation for the workplace: a notification for risk categories 1 and 2, a permit for 3 and 4 (act 78/2004
                  Sb.). It covers the GMOs it names, each up to its category. Category 1 starts on the day of the notification, category 2 on its 45th day or
                  the ministry&apos;s earlier consent, a permit on the day it takes effect.
                </Typography>
                <GmoAuthorisations labId={labId} />
                <Typography component="h2" variant="h5" sx={{ mt: 4, mb: 1 }}>
                  End of the quarantine activity
                </Typography>
                <Typography sx={{ mb: 2 }}>
                  A lab tells ÚKZÚZ of the end of its activity with quarantine material at least a month before it ends (ÚKZÚZ guide for confinement
                  facilities). The lab is asked 45 days before a quarantine pest permit ends unless another permit carries the activity on, and once the last
                  material of a quarantine pest strain was destroyed.
                </Typography>
                <QuarantineEndNotices labId={labId} />
              </>
            ) : (
              <Typography>Only managers see the lab&apos;s permits.</Typography>
            )}
          </>
        )}
      </LabGate>
    </section>
  )
}
