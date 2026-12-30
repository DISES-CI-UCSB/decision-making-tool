import { A11yModule } from '@angular/cdk/a11y';
import {
  Component,
  ElementRef,
  EventEmitter,
  HostListener,
  Injector,
  OnDestroy,
  Output,
  ViewChild,
  afterNextRender,
  computed,
  inject,
  signal,
} from '@angular/core';
import { AuthService } from '@core/services/auth.service';
import {
  BackendApiError,
  BackendSessionService,
  type BackendUserRecord,
} from '@core/services/backend-session.service';
import { testGoogleIdToken } from '@core/services/test-sign-in-hook';
import { TranslatePipe, TranslateService } from '@ngx-translate/core';
import { environment } from '../../../../environments/environment';
import {
  GIS_SIGN_IN_CANCELLED_MESSAGE,
  GIS_BUTTON_UNAVAILABLE_MESSAGE,
  GoogleIdentityService,
  type GoogleProfile,
} from '../services/google-identity.service';
import {
  AUTH_ERROR_CODE_EXPIRED,
  AUTH_ERROR_INVALID_OTP,
  AUTH_ERROR_USER_TOKEN_EXPIRED,
  TOTP_ALREADY_ENROLLED_CODE,
  TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE,
  TOTP_ENROLLMENT_REPLACE_WARNING,
  TOTP_ENROLLMENT_UNCONFIRMED_CODE,
  TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE,
  TOTP_INVALID_FORMAT_CODE,
  TOTP_ISSUER,
  TOTP_RESTART_MESSAGE,
  TotpMfaService,
  isAuthError,
  isTotpMfaError,
  totpMessageKey,
  totpSupportCode,
  toTotpMfaError,
  type TotpChallengeSession,
  type TotpEnrollmentSession,
  type TotpErrorKind,
  type TotpMfaError,
} from '../services/totp-mfa.service';

export const ACCOUNT_NOT_ACTIVE_MESSAGE =
  'This Google account is not active. Contact an administrator for help.';

const ACCOUNT_NOT_ACTIVE_KEY = 'auth.modal.errors.accountNotActive';
const SIGN_IN_UNFINISHED_KEY = 'auth.modal.errors.signInUnfinished';
const GOOGLE_BUTTON_UNAVAILABLE_KEY = 'auth.modal.errors.googleButtonUnavailable';
const GOOGLE_BUTTON_MIN_WIDTH = 200;
const GOOGLE_BUTTON_MAX_WIDTH = 400;
const SIGN_IN_CANCELLED_KEY = 'auth.modal.errors.signInCancelled';
const SIGN_IN_NOT_AVAILABLE_KEY = 'auth.modal.errors.signInNotAvailable';

const GOOGLE_ERROR_KEYS: Readonly<Record<string, string>> = {
  'auth/popup-closed-by-user': SIGN_IN_CANCELLED_KEY,
  'auth/cancelled-popup-request': SIGN_IN_CANCELLED_KEY,
  'auth/user-cancelled': SIGN_IN_CANCELLED_KEY,
  'auth/popup-blocked': 'auth.modal.errors.popupBlocked',
  'auth/network-request-failed': 'auth.modal.errors.network',
  unavailable: 'auth.modal.errors.network',
  'auth/too-many-requests': 'auth.modal.errors.tooManyRequests',
  'auth/user-disabled': ACCOUNT_NOT_ACTIVE_KEY,
  account_disabled: ACCOUNT_NOT_ACTIVE_KEY,
  account_inactive: ACCOUNT_NOT_ACTIVE_KEY,
  google_account_mismatch: 'auth.modal.errors.googleAccountMismatch',
  auth_not_configured: SIGN_IN_NOT_AVAILABLE_KEY,
  database_not_configured: SIGN_IN_NOT_AVAILABLE_KEY,
  database_unavailable: SIGN_IN_NOT_AVAILABLE_KEY,
};

export type AuthModalState = 'entry' | 'scannerRemovalNotice' | 'mfaEnroll' | 'mfaChallenge';
export type GoogleSignInContinuation = 'first-factor' | 'challenge';

@Component({
  selector: 'app-auth-modal',
  standalone: true,
  imports: [A11yModule, TranslatePipe],
  templateUrl: './auth-modal.html',
  styleUrl: './auth-modal.scss',
})
export class AuthModalComponent implements OnDestroy {
  private readonly authService = inject(AuthService);
  private readonly backendSession = inject(BackendSessionService);
  private readonly googleIdentity = inject(GoogleIdentityService);
  private readonly totpMfa = inject(TotpMfaService);
  private readonly translate = inject(TranslateService);
  private readonly injector = inject(Injector);
  private readonly host = inject(ElementRef<HTMLElement>);
  private readonly backgroundInertElements: HTMLElement[] = [];
  private openerElement: HTMLElement | null = null;

  @Output() readonly closeRequested = new EventEmitter<void>();

  @ViewChild('modalCard', { static: false })
  private readonly modalCardRef?: ElementRef<HTMLElement>;

  /** Google's rendered button mounts here; set again whenever the entry view re-renders. */
  @ViewChild('googleButtonHost')
  protected set googleButtonHost(ref: ElementRef<HTMLElement> | undefined) {
    const element = ref?.nativeElement ?? null;
    if (element && element !== this.renderedButtonHost) {
      this.renderedButtonHost = element;
      void Promise.resolve().then(() => this.mountGoogleButton(element));
    } else if (!element) {
      this.renderedButtonHost = null;
    }
  }

  private renderedButtonHost: HTMLElement | null = null;

  @ViewChild('totpCodeInput')
  private readonly totpCodeInputRef?: ElementRef<HTMLInputElement>;

  protected readonly state = signal<AuthModalState>('entry');
  protected readonly isSubmitting = signal(false);
  protected readonly googleButtonLoading = signal(false);
  /** `loginError` and `totpError` hold translation keys, so open messages follow the language. */
  protected readonly loginError = signal<string | null>(null);
  protected readonly loginSupportCode = signal<string | null>(null);
  protected readonly loginStatus = signal<string | null>(null);
  protected readonly totpIssuer = TOTP_ISSUER;
  protected readonly enrollmentReplaceWarningKey = totpMessageKey(TOTP_ENROLLMENT_REPLACE_WARNING);
  protected readonly accountEmailLinkDomain = environment.firebase.config.authDomain;
  protected readonly totpCode = signal('');
  protected readonly totpError = signal<string | null>(null);
  protected readonly totpErrorKind = signal<TotpErrorKind | null>(null);
  protected readonly enrollmentSupportCode = signal<string | null>(null);
  protected readonly mfaEnrollment = signal<TotpEnrollmentSession | null>(null);
  protected readonly totpChallenge = signal<TotpChallengeSession | null>(null);

  protected readonly modalTitleId = computed(() => {
    switch (this.state()) {
      case 'scannerRemovalNotice':
        return 'auth-modal-scanner-removal-notice-title';
      case 'mfaEnroll':
        return 'auth-modal-mfa-enroll-title';
      case 'mfaChallenge':
        return 'auth-modal-mfa-challenge-title';
      default:
        return 'auth-modal-title';
    }
  });

  protected readonly canSubmitTotp = computed(() => /^\d{6}$/.test(this.totpCode()));

  constructor() {
    this.rememberOpener();
    afterNextRender(() => this.prepareOpenDialog(), { injector: this.injector });
    if (this.authService.mfaEnrollmentRequired$() && this.backendSession.currentUser) {
      void this.resumeRequiredEnrollment();
    }
  }

  ngOnDestroy(): void {
    this.restoreBackgroundAccess();
    const opener = this.openerElement;
    this.openerElement = null;
    if (opener?.isConnected) {
      opener.focus();
    }
  }

  @HostListener('document:keydown.escape')
  protected onEscape(): void {
    void this.requestClose();
  }

  protected onScrimClick(event: MouseEvent): void {
    const card = this.modalCardRef?.nativeElement;
    if (card && event.target instanceof Node && card.contains(event.target)) {
      return;
    }
    void this.requestClose();
  }

  protected requestClose(): void {
    if (this.isSubmitting()) {
      return;
    }
    if (this.state() === 'mfaEnroll' || this.state() === 'scannerRemovalNotice') {
      this.preserveAccountAndClose();
      return;
    }
    if (this.state() === 'mfaChallenge') {
      void this.abortMfaAndClose();
      return;
    }
    this.closeRequested.emit();
  }

  /** Only e2e builds with the test sign-in hook use the custom button; everyone else gets Google's. */
  protected useTestSignInButton(): boolean {
    return testGoogleIdToken() !== null;
  }

  protected async chooseGoogleFromEntry(): Promise<void> {
    await this.beginGoogleSignIn();
  }

  protected async onGoogleCredential(credential: string): Promise<void> {
    await this.beginGoogleSignIn(credential);
  }

  private async mountGoogleButton(host: HTMLElement): Promise<void> {
    this.googleButtonLoading.set(true);
    const language = this.translate.getCurrentLang() || this.translate.getDefaultLang() || 'en';
    const width = Math.min(
      GOOGLE_BUTTON_MAX_WIDTH,
      Math.max(GOOGLE_BUTTON_MIN_WIDTH, Math.round(host.clientWidth || GOOGLE_BUTTON_MAX_WIDTH)),
    );
    try {
      await this.googleIdentity.renderButton(
        host,
        { locale: language.startsWith('es') ? 'es' : 'en', width },
        (credential) => void this.onGoogleCredential(credential),
      );
    } catch {
      if (this.renderedButtonHost === host) {
        this.loginError.set(GOOGLE_BUTTON_UNAVAILABLE_KEY);
      }
    } finally {
      this.googleButtonLoading.set(false);
    }
  }

  protected updateTotpCode(value: string): void {
    this.totpCode.set(value.replace(/\D/g, '').slice(0, 6));
    this.totpError.set(null);
    this.totpErrorKind.set(null);
    this.enrollmentSupportCode.set(null);
  }

  protected async submitTotpEnrollment(): Promise<void> {
    if (!this.canSubmitTotp() || this.isSubmitting() || this.totpErrorKind() === 'restart') {
      return;
    }
    const session = this.mfaEnrollment();
    const user = this.backendSession.currentUser;
    if (!session || !user) {
      this.applyRestartError(TOTP_RESTART_MESSAGE);
      return;
    }
    this.isSubmitting.set(true);
    this.totpError.set(null);
    this.enrollmentSupportCode.set(null);
    try {
      await this.totpMfa.completeEnrollment(user.uid, session, this.totpCode());
      await this.finishVerifiedEnrollment();
    } catch (error) {
      const mapped = isTotpMfaError(error) ? error : toTotpMfaError(error);
      this.applyTotpError(mapped);
    } finally {
      this.isSubmitting.set(false);
    }
  }

  protected async submitTotpChallenge(): Promise<void> {
    if (!this.canSubmitTotp() || this.isSubmitting() || this.totpErrorKind() === 'restart') {
      return;
    }
    const session = this.totpChallenge();
    if (!session) {
      this.applyRestartError(TOTP_RESTART_MESSAGE);
      return;
    }
    this.isSubmitting.set(true);
    this.totpError.set(null);
    this.enrollmentSupportCode.set(null);
    try {
      const user = await this.totpMfa.completeChallenge(session, this.totpCode());
      const profile = this.googleIdentity.profileFromBackendUser(user);
      await this.continueAfterGoogleSignIn(profile, 'challenge');
    } catch (error) {
      this.applyTotpError(error);
    } finally {
      this.isSubmitting.set(false);
    }
  }

  protected cancelMfa(): void {
    void this.requestClose();
  }

  protected async setUpAgainAfterScannerNotice(): Promise<void> {
    if (this.isSubmitting()) {
      return;
    }
    const user = this.backendSession.currentUser;
    if (!user) {
      this.state.set('mfaEnroll');
      this.applyRestartError(TOTP_RESTART_MESSAGE);
      return;
    }
    this.isSubmitting.set(true);
    try {
      await this.enterEnrollment(user, user.email || user.displayName || '', {
        skipFactorCheck: true,
      });
    } finally {
      this.isSubmitting.set(false);
    }
    this.requestTotpFocus();
  }

  protected async replaceUnconfirmedAuthenticator(): Promise<void> {
    if (this.isSubmitting() || this.totpErrorKind() !== 'recover') {
      return;
    }
    const user = this.backendSession.currentUser;
    const previous = this.mfaEnrollment();
    if (!user || !previous) {
      this.applyRestartError(TOTP_RESTART_MESSAGE);
      return;
    }
    this.isSubmitting.set(true);
    this.totpMfa.forgetOpenEnrollment(user.uid);
    try {
      const enrollment = await this.totpMfa.beginEnrollment(
        user,
        user.email || user.displayName || '',
        { replace: true },
      );
      this.mfaEnrollment.set(enrollment);
      this.clearTotpFields();
    } catch (error) {
      this.mfaEnrollment.set(previous);
      this.totpMfa.rememberOpenEnrollment(user.uid, previous);
      this.totpMfa.markEnrollmentUnconfirmed(user.uid);
      if (isTotpMfaError(error) && error.code === TOTP_ALREADY_ENROLLED_CODE) {
        await this.finishVerifiedEnrollment();
        return;
      }
      if (isTotpMfaError(error)) {
        this.applyTotpError(error);
        return;
      }
      this.holdEnrollmentForRecovery(
        TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE,
        TOTP_ENROLLMENT_UNCONFIRMED_CODE,
      );
    } finally {
      this.isSubmitting.set(false);
    }
  }

  protected async returnToGoogleSignIn(): Promise<void> {
    if (this.isSubmitting()) {
      return;
    }
    const errorKey = this.totpError() ?? totpMessageKey(TOTP_RESTART_MESSAGE);
    const preserveIdentity = this.state() === 'mfaEnroll' && this.mfaEnrollment() === null;
    if (preserveIdentity) {
      this.clearMfaSessions();
    } else {
      await this.abortMfaSessions();
    }
    this.resetForms();
    this.loginError.set(errorKey);
    this.state.set('entry');
  }

  private async beginGoogleSignIn(credential?: string): Promise<void> {
    if (this.isSubmitting()) {
      return;
    }
    this.isSubmitting.set(true);
    this.loginError.set(null);
    this.loginSupportCode.set(null);
    this.loginStatus.set(null);
    try {
      const result = await this.googleIdentity.signIn(credential);
      if (result.kind === 'totp-assertion-required') {
        this.enterMfaChallenge(result.assertion);
        return;
      }
      if (result.kind === 'completed') {
        await this.continueAfterGoogleSignIn(
          result.profile,
          'first-factor',
          result.authenticatorSetupRecorded,
        );
      }
    } catch (error) {
      this.showGoogleError(error);
    } finally {
      this.isSubmitting.set(false);
    }
    if (this.isMfaState()) {
      this.requestTotpFocus();
    } else if (this.state() === 'scannerRemovalNotice') {
      afterNextRender(() => this.focusControl('auth-modal-scanner-removal-notice-setup-btn'), {
        injector: this.injector,
      });
    }
  }

  private enterMfaChallenge(session: TotpChallengeSession): void {
    this.clearTotpFields();
    this.totpChallenge.set(session);
    this.state.set('mfaChallenge');
  }

  private async continueAfterGoogleSignIn(
    profile: GoogleProfile,
    continuation: GoogleSignInContinuation,
    authenticatorSetupRecorded = false,
  ): Promise<void> {
    if (continuation === 'challenge') {
      await this.finishMfaVerifiedSignIn();
      return;
    }

    const user = this.backendSession.currentUser;
    if (!user) {
      this.loginError.set(SIGN_IN_UNFINISHED_KEY);
      this.state.set('entry');
      return;
    }

    if (user.status === 'denied') {
      this.totpMfa.clearEnrollmentInProgress(user.uid);
      await this.authService.logout();
      this.loginError.set(ACCOUNT_NOT_ACTIVE_KEY);
      this.state.set('entry');
      return;
    }

    if (this.backendSession.totpVerified$()) {
      await this.finishMfaVerifiedSignIn();
      return;
    }

    this.totpMfa.markEnrollmentInProgress(user.uid);
    if (authenticatorSetupRecorded) {
      this.state.set('scannerRemovalNotice');
      return;
    }

    await this.enterEnrollment(user, user.email || profile.email || profile.name, {
      skipFactorCheck: true,
    });
  }

  private async resumeRequiredEnrollment(): Promise<void> {
    this.state.set('mfaEnroll');
    this.isSubmitting.set(true);
    try {
      const user = this.backendSession.currentUser;
      if (!user) {
        this.applyRestartError(TOTP_RESTART_MESSAGE);
        return;
      }
      await this.enterEnrollment(user, user.email || user.displayName || '');
    } finally {
      this.isSubmitting.set(false);
    }
    this.requestTotpFocus();
  }

  private async enterEnrollment(
    user: BackendUserRecord,
    accountName: string,
    options?: { skipFactorCheck?: boolean },
  ): Promise<void> {
    this.totpMfa.markEnrollmentInProgress(user.uid);
    const existing = this.totpMfa.openEnrollmentFor(user.uid);
    this.clearTotpFields();
    this.state.set('mfaEnroll');
    if (existing) {
      this.mfaEnrollment.set(existing);
      this.isSubmitting.set(false);
      if (this.totpMfa.enrollmentNeedsRecovery(user.uid)) {
        this.holdEnrollmentForRecovery(
          TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE,
          TOTP_ENROLLMENT_UNCONFIRMED_CODE,
        );
      }
      return;
    }
    this.mfaEnrollment.set(null);
    if (!options?.skipFactorCheck) {
      try {
        if (await this.totpMfa.userHasEnrolledTotp()) {
          await this.finishVerifiedEnrollment();
          return;
        }
      } catch (error) {
        if (isTotpMfaError(error) && error.code === TOTP_ALREADY_ENROLLED_CODE) {
          await this.finishVerifiedEnrollment();
          return;
        }
        this.holdIdentityAfterResumeFailure(error);
        return;
      }
    }
    try {
      const enrollment = await this.totpMfa.beginEnrollment(user, accountName, {
        skipEnrolledCheck: true,
      });
      this.mfaEnrollment.set(enrollment);
      this.isSubmitting.set(false);
    } catch (error) {
      if (isTotpMfaError(error) && error.code === TOTP_ALREADY_ENROLLED_CODE) {
        await this.finishVerifiedEnrollment();
        return;
      }
      this.holdIdentityAfterResumeFailure(error);
    }
  }

  private isMfaState(): boolean {
    const state = this.state();
    return state === 'mfaEnroll' || state === 'mfaChallenge';
  }

  private preserveAccountAndClose(): void {
    this.resetForms();
    this.state.set('entry');
    this.closeRequested.emit();
  }

  private async abortMfaAndClose(): Promise<void> {
    await this.abortMfaSessions();
    this.resetForms();
    this.state.set('entry');
    this.closeRequested.emit();
  }

  private async abortMfaSessions(): Promise<void> {
    this.clearMfaSessions();
    await this.authService.logout();
  }

  private applyTotpError(error: unknown): void {
    const mapped = isTotpMfaError(error) ? error : toTotpMfaError(error);
    if (this.mfaEnrollment()) {
      this.applyDisplayedEnrollmentError(mapped);
      return;
    }
    if (mapped.kind === 'recover' || mapped.code === TOTP_ENROLLMENT_UNCONFIRMED_CODE) {
      this.holdEnrollmentForRecovery(mapped.message, mapped.code);
      return;
    }
    this.totpErrorKind.set(mapped.kind);
    this.totpError.set(totpMessageKey(mapped.message));
    this.enrollmentSupportCode.set(
      this.state() === 'mfaEnroll' ? totpSupportCode(mapped.code) : null,
    );
    if (mapped.kind === 'retry') {
      this.totpCode.set('');
      this.requestTotpFocus();
      return;
    }
    this.signOutForRestart();
  }

  private applyDisplayedEnrollmentError(error: TotpMfaError): void {
    if (this.isRetryableEnrollmentCode(error)) {
      this.holdEnrollmentForRetry(error.message, error.code);
      return;
    }
    if (error.code === AUTH_ERROR_USER_TOKEN_EXPIRED || error.code === 'token_expired') {
      this.restartExpiredEnrollmentSession(error);
      return;
    }
    const message =
      error.kind === 'recover' || error.code === TOTP_ENROLLMENT_UNCONFIRMED_CODE
        ? error.message
        : TOTP_ENROLLMENT_REPLACE_REQUIRED_MESSAGE;
    this.holdEnrollmentForRecovery(message, error.code);
  }

  private restartExpiredEnrollmentSession(error: TotpMfaError): void {
    this.totpMfa.forgetOpenEnrollment(this.backendSession.currentUser?.uid);
    this.applyRestartError(error.message);
    this.enrollmentSupportCode.set(totpSupportCode(error.code));
  }

  private isRetryableEnrollmentCode(error: TotpMfaError): boolean {
    return (
      error.code === AUTH_ERROR_INVALID_OTP ||
      error.code === AUTH_ERROR_CODE_EXPIRED ||
      error.code === TOTP_INVALID_FORMAT_CODE
    );
  }

  private holdIdentityAfterResumeFailure(error: unknown): void {
    const mapped = isTotpMfaError(error) ? error : toTotpMfaError(error);
    this.mfaEnrollment.set(null);
    this.totpErrorKind.set('restart');
    this.totpError.set(totpMessageKey(mapped.message));
    this.enrollmentSupportCode.set(totpSupportCode(mapped.code));
    this.totpCode.set('');
    this.isSubmitting.set(false);
    this.requestTotpFocus();
  }

  private holdEnrollmentForRetry(message: string, code?: string): void {
    this.totpErrorKind.set('retry');
    this.totpError.set(totpMessageKey(message));
    this.enrollmentSupportCode.set(totpSupportCode(code));
    this.totpCode.set('');
    this.requestTotpFocus();
  }

  private holdEnrollmentForRecovery(message: string, code?: string): void {
    const uid = this.backendSession.currentUser?.uid;
    if (uid) {
      this.totpMfa.markEnrollmentUnconfirmed(uid);
    }
    this.totpErrorKind.set('recover');
    this.totpError.set(totpMessageKey(message));
    this.enrollmentSupportCode.set(totpSupportCode(code));
    this.totpCode.set('');
    this.requestTotpFocus();
  }

  private requestTotpFocus(): void {
    afterNextRender(
      () => {
        this.totpCodeInputRef?.nativeElement.focus();
      },
      { injector: this.injector },
    );
  }

  private rememberOpener(): void {
    const active = document.activeElement;
    if (
      active instanceof HTMLElement &&
      active !== document.body &&
      !this.host.nativeElement.contains(active)
    ) {
      this.openerElement = active;
    }
  }

  private prepareOpenDialog(): void {
    this.focusPreferredControl();
    this.hideBackgroundFromAssistiveTech();
  }

  private focusPreferredControl(): void {
    const preferredId =
      this.state() === 'mfaEnroll'
        ? this.totpErrorKind() === 'restart'
          ? 'auth-modal-mfa-enroll-restart-btn'
          : 'auth-modal-mfa-enroll-code-input'
        : this.state() === 'mfaChallenge'
          ? 'auth-modal-mfa-challenge-code-input'
          : 'auth-modal-entry-google-btn';
    if (this.focusControl(preferredId)) {
      return;
    }
    this.focusControl('auth-modal-close-button');
  }

  private focusControl(id: string): boolean {
    const target = this.host.nativeElement.querySelector(`#${id}`);
    if (!(target instanceof HTMLElement) || target.hasAttribute('disabled')) {
      return false;
    }
    target.focus();
    return document.activeElement === target;
  }

  private hideBackgroundFromAssistiveTech(): void {
    const dialogNode = this.host.nativeElement.querySelector('#auth-modal-overlay');
    if (!(dialogNode instanceof HTMLElement)) {
      return;
    }
    let current: HTMLElement | null = dialogNode;
    while (current && current !== document.body) {
      const parent: HTMLElement | null =
        current.parentElement instanceof HTMLElement ? current.parentElement : null;
      if (!parent) {
        break;
      }
      for (const sibling of Array.from(parent.children)) {
        if (!(sibling instanceof HTMLElement) || sibling === current) {
          continue;
        }
        if (sibling.classList.contains('cdk-focus-trap-anchor') || sibling.hasAttribute('inert')) {
          continue;
        }
        sibling.setAttribute('inert', '');
        sibling.setAttribute('data-auth-modal-background-inert', '');
        this.backgroundInertElements.push(sibling);
      }
      current = parent;
    }
  }

  private restoreBackgroundAccess(): void {
    for (const element of this.backgroundInertElements) {
      element.removeAttribute('inert');
      element.removeAttribute('data-auth-modal-background-inert');
    }
    this.backgroundInertElements.length = 0;
  }

  private applyRestartError(message: string): void {
    this.totpErrorKind.set('restart');
    this.totpError.set(totpMessageKey(message));
    this.enrollmentSupportCode.set(null);
    this.signOutForRestart();
  }

  private signOutForRestart(): void {
    this.mfaEnrollment.set(null);
    this.totpChallenge.set(null);
    void this.authService.logout();
  }

  private clearTotpFields(): void {
    this.totpCode.set('');
    this.totpError.set(null);
    this.totpErrorKind.set(null);
    this.enrollmentSupportCode.set(null);
  }

  private clearMfaSessions(): void {
    this.mfaEnrollment.set(null);
    this.totpChallenge.set(null);
    this.clearTotpFields();
  }

  private async finishMfaVerifiedSignIn(): Promise<void> {
    const user = this.backendSession.currentUser;
    if (!user) {
      this.loginError.set(SIGN_IN_UNFINISHED_KEY);
      this.state.set('entry');
      return;
    }
    if (user.status === 'denied') {
      this.totpMfa.clearEnrollmentInProgress(user.uid);
      await this.authService.logout();
      this.loginError.set(ACCOUNT_NOT_ACTIVE_KEY);
      this.state.set('entry');
      return;
    }
    await this.finishVerifiedEnrollment();
  }

  private async finishVerifiedEnrollment(): Promise<void> {
    try {
      await this.authService.refreshCurrentUserTier();
    } catch {
      this.holdEnrollmentForRecovery(
        TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE,
        TOTP_ENROLLMENT_UNCONFIRMED_CODE,
      );
      return;
    }
    if (this.authService.mfaEnrollmentRequired$()) {
      this.holdEnrollmentForRecovery(
        TOTP_ENROLLMENT_UNCONFIRMED_MESSAGE,
        TOTP_ENROLLMENT_UNCONFIRMED_CODE,
      );
      return;
    }
    this.totpMfa.forgetOpenEnrollment(this.backendSession.currentUser?.uid);
    this.resetForms();
    this.state.set('entry');
    this.closeRequested.emit();
  }

  /** Never shows the thrown text, which is English and written for developers. */
  private showGoogleError(error: unknown): void {
    if (isTotpMfaError(error)) {
      this.loginError.set(totpMessageKey(error.message));
      return;
    }
    if (error instanceof Error && error.message === GIS_SIGN_IN_CANCELLED_MESSAGE) {
      this.loginError.set(SIGN_IN_CANCELLED_KEY);
      return;
    }
    if (error instanceof Error && error.message === GIS_BUTTON_UNAVAILABLE_MESSAGE) {
      this.loginError.set(GOOGLE_BUTTON_UNAVAILABLE_KEY);
      return;
    }
    // BackendApiError carries the backend's error status (for example `account_inactive`) as its code.
    const code = error instanceof BackendApiError || isAuthError(error) ? error.code : '';
    const knownKey = GOOGLE_ERROR_KEYS[code];
    this.loginError.set(knownKey ?? 'auth.modal.errors.signInFailed');
    this.loginSupportCode.set(knownKey ? null : totpSupportCode(code));
  }

  private resetForms(): void {
    this.loginError.set(null);
    this.loginSupportCode.set(null);
    this.loginStatus.set(null);
    this.clearMfaSessions();
  }
}
