import { Link, Navigate, useLocation } from "react-router-dom";
import { Button, EmptyState } from "../../components/ui";
import { LogoLoader } from "../../components/brand/BoxLoader";
import { BackupRestoreOperation, isRestoreId } from "./BackupRestoreOperation";
import { ChangePasswordGate } from "./ChangePasswordGate";
import { LoginPanel } from "./LoginPanel";
import { MakerspacePicker } from "./MakerspacePicker";
import { StaffAccessDenied } from "./StaffAccessDenied";
import { StaffWorkspace } from "./StaffWorkspace";
import { StaffPlatformPage } from "./StaffPlatformPage";
import { ORGANIZATION_CONSOLE_PATH, organizationConsoleAvailable, StaffOrganizationPage } from "../organizations/StaffOrganizationPage";
import { RecoveryQuarantinePanel } from "./RecoveryQuarantinePanel";
import { useStaffSession } from "./useStaffSession";
import { canManagePlatform, hasOperationalOverride, isGlobalStaffAdmin } from "./staffSelection";
import { tabFromStaffPath } from "./staffTabs";

// Route-level wait: the DS box-open loader (the animated mark) centred on the page, with the reason in words.
function StaffLoading({ message }: { message: string }) {
  return (
    <main className="grid min-h-dvh place-items-center bg-subtle px-4 text-center text-ink">
      <LogoLoader label={message} showLabel />
    </main>
  );
}

export function StaffApp({ guestOnly = false }: { guestOnly?: boolean }) {
  const location = useLocation();
  const restoreId = new URLSearchParams(location.search).get("restore");
  if (!guestOnly && location.pathname === "/admin/platform" && restoreId && isRestoreId(restoreId)) {
    return (
      <main className="mx-auto grid max-w-5xl gap-5 px-4 py-8 text-ink">
        <h1 className="text-heading">Restore decision</h1>
        <BackupRestoreOperation key={restoreId} id={restoreId} />
        <Button asChild className="justify-self-start"><Link to="/admin/platform">Platform settings</Link></Button>
      </main>
    );
  }
  return <StaffConsole guestOnly={guestOnly} />;
}

function StaffConsole({ guestOnly }: { guestOnly: boolean }) {
  const location = useLocation();
  const {
    activeMakerspace,
    chooseMakerspace,
    login,
    makerspaces,
    queryClient,
    recovery,
    refreshAuthUser,
    restoring,
    identityReady,
    authorizationError,
    makerspacesLoading,
    retryMakerspaces,
    selection,
    sessionNotice,
    selected,
    setTab,
    setUser,
    signOut,
    singleTenantLocked,
    socialLoginSucceeded,
    tenant,
    user,
  } = useStaffSession(guestOnly);
  if (restoring) {
    return <StaffLoading message="Restoring session…" />;
  }

  if (!user) {
    return (
      <LoginPanel
        error={login.error?.message}
        notice={sessionNotice}
        guestOnly={guestOnly}
        isPending={login.isPending}
        onSubmit={login.mutate}
        onSocialSuccess={socialLoginSucceeded}
      />
    );
  }

  if (user.must_change_password) {
    return (
      <ChangePasswordGate
        username={user.username}
        onChanged={() => {
          // Clear the gate AND drop any error-cached protected queries so the
          // console opens with fresh data instead of a stale 403.
          queryClient.invalidateQueries({ queryKey: ["staff", "makerspaces"] });
          setUser({ ...user, must_change_password: false });
          refreshAuthUser();
        }}
        onSignOut={signOut}
      />
    );
  }

  const isSuperadmin = isGlobalStaffAdmin(user);

  if (isSuperadmin && recovery.data?.mode === "quarantined") {
    return (
      <RecoveryQuarantinePanel
        state={recovery.data}
        onAcknowledged={(next) => {
          queryClient.setQueryData(["deployment-recovery-state"], next);
          queryClient.invalidateQueries({ queryKey: ["staff", "makerspaces"] });
        }}
      />
    );
  }

  if (!identityReady) {
    if (!authorizationError) return <StaffLoading message="Checking account access…" />;
    return (
      <main className="grid min-h-dvh place-items-center bg-subtle px-4 text-ink">
        <EmptyState title="Couldn't verify account access" description="Retry to check your current permissions before opening staff pages."
          action={<div className="flex flex-wrap justify-center gap-2">
            <Button variant="primary" onClick={refreshAuthUser}>Retry account access</Button>
            <Button variant="secondary" onClick={signOut}>Sign out</Button>
          </div>} />
      </main>
    );
  }

  const platformAvailable = canManagePlatform(user, singleTenantLocked);
  const originLocked = singleTenantLocked || user.staff_context?.scope_kind === "makerspace";
  if (!guestOnly && tabFromStaffPath(location.pathname, false) === "platform") {
    if (location.pathname !== "/admin/platform") return <Navigate replace to="/admin/platform" />;
    if (!platformAvailable) return (
      <main className="grid min-h-dvh place-items-center bg-subtle px-4 text-ink">
        <EmptyState title="Platform settings unavailable" description={originLocked
          ? "This site's staff session is pinned to its makerspace. Sign in through the operator-configured shared portal for platform settings."
          : "This session does not have verified platform management access. Sign in through a trusted platform portal with a permitted global account."}
          action={<div className="flex flex-wrap justify-center gap-2">
            <Button asChild variant="primary"><Link to="/admin">Staff console</Link></Button>
            <Button variant="secondary" onClick={signOut}>Sign out</Button>
          </div>} />
      </main>
    );
    return <StaffPlatformPage user={user} onSignOut={signOut} makerspaces={makerspaces.data ?? []}
      loading={makerspacesLoading} error={makerspaces.isError}
      onRetry={retryMakerspaces} onSelect={chooseMakerspace} />;
  }

  // Organizations span makerspaces, so their page sits outside any workspace -- reachable
  // even by an org admin who holds no makerspace role. Offered only to actors whose auth
  // payload lists an organization role; anyone else is sent back to the console.
  const organizationAvailable = !guestOnly && organizationConsoleAvailable(user, singleTenantLocked);
  if (!guestOnly && tabFromStaffPath(location.pathname, false) === "organization") {
    if (!organizationAvailable) return <Navigate replace to="/admin" />;
    if (location.pathname !== ORGANIZATION_CONSOLE_PATH) return <Navigate replace to={ORGANIZATION_CONSOLE_PATH} />;
    return <StaffOrganizationPage user={user} onSignOut={signOut} />;
  }

  const globalPicker = !guestOnly && !singleTenantLocked && isSuperadmin && location.pathname.replace(/\/+$/, "") === "/admin";
  if (selection.kind === "loading" && !(globalPicker && makerspacesLoading)) {
    return <StaffLoading message="Checking makerspace access…" />;
  }

  if (singleTenantLocked && selection.kind === "unavailable") {
    return (
      <StaffAccessDenied
        makerspaceName={tenant.bootstrap?.makerspace.name}
        onSignOut={signOut}
      />
    );
  }

  if (singleTenantLocked && selection.kind === "error") {
    return (
      <main className="grid min-h-dvh place-items-center bg-subtle px-4 text-ink">
        <EmptyState
          title="Couldn't check makerspace access"
          description="Retry to check whether this account can operate this site's makerspace."
          action={<div className="flex flex-wrap justify-center gap-2">
            <Button variant="primary" onClick={retryMakerspaces}>Retry</Button>
            <Button variant="secondary" onClick={signOut}>Sign out</Button>
          </div>}
        />
      </main>
    );
  }

  if (selection.kind !== "selected") {
    return (
      <MakerspacePicker
        makerspaces={makerspaces.data ?? []}
        loading={makerspacesLoading}
        error={selection.kind === "error"}
        unavailable={selection.kind === "unavailable"}
        globalAdmin={isSuperadmin}
        platformAvailable={!guestOnly && platformAvailable}
        organizationAvailable={organizationAvailable}
        originLocked={originLocked}
        onRetry={retryMakerspaces}
        username={user.username}
        onSelect={chooseMakerspace}
        onSignOut={signOut}
      />
    );
  }

  const activeMembership = user.makerspaces.find((item) => item.id === selected);
  const activeActions = activeMembership?.actions ?? [];
  const makerspaceList = makerspaces.data ?? [];
  const operationalSuperadmin = hasOperationalOverride(user, activeMakerspace);

  return (
    <StaffWorkspace
      activeMakerspace={activeMakerspace}
      actions={activeActions}
      canConfigureMachineTypes={activeMembership?.can_configure_machine_types ?? operationalSuperadmin}
      isMachineOnly={activeMembership?.is_machine_only ?? false}
      canSeeMachines={activeMembership?.can_see_machines}
      guestOnly={guestOnly}
      isSuperadmin={operationalSuperadmin}
      makerspaces={makerspaceList}
      onAuthRefresh={refreshAuthUser}
      selected={selected}
      setSelected={chooseMakerspace}
      setTab={setTab}
      signOut={signOut}
      singleTenantLocked={singleTenantLocked}
      user={user}
    />
  );
}
