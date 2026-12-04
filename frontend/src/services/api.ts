import type {
  AuthResponse, ChildProfile, LessonSummary, LessonPackage, TermSummary, MistakeEntry,
  DiagnosticQuestion, DiagnosticResult, LearningPlan, TaxInvoiceData, PaymentReceipt, VoucherRedeemResult,
  SpeechEvaluationResult, PriceQuote, Subscription, PromoCodeInfo
} from '../types';

export type CheckoutBody = {
  child_id: string; plan: 'term' | 'annual'; terms?: number[]; promo_code?: string; auto_renew?: boolean;
  /** USD or AED: the parent's choice. */
  currency?: 'USD' | 'AED';
  /** The upgrade prompt that led here (upgrade report). */
  source?: string;
};

export const API_BASE = ((import.meta as any).env?.VITE_API_URL ?? '');

export function createApiUrl(path: string): URL {
  const base = API_BASE.startsWith('http')
    ? API_BASE
    : (typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8000');
  const cleanPath = path.startsWith('/') ? path : `/${path}`;
  const fullPath = API_BASE.startsWith('http') ? `${API_BASE}${cleanPath}` : cleanPath;
  return new URL(fullPath, base);
}

function getAuthHeader(): Record<string, string> {
  const token = localStorage.getItem('fahim_token');
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function parseErrorDetail(res: Response, fallback: string): Promise<string> {
  try {
    const text = await res.text();
    try {
      const data = JSON.parse(text);
      if (typeof data?.detail === 'string') return data.detail;
      if (Array.isArray(data?.detail) && data.detail[0]?.msg) return data.detail[0].msg;
      return fallback;
    } catch {
      return fallback;
    }
  } catch {
    return fallback;
  }
}

// Central transport: every application API request carries the current session.
async function jsonOrThrow(res: Response) {
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : `Request failed (${res.status})`);
  return data;
}

export async function authenticatedFetch(input: RequestInfo | URL, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  const token = localStorage.getItem('fahim_token');
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const res = await fetch(input, { ...init, headers });

  const urlStr = typeof input === 'string' ? input : (input instanceof Request ? input.url : input.toString());
  const isAuthLoginEndpoint = urlStr.includes('/api/auth/login') ||
    urlStr.includes('/api/auth/student-pin-login') ||
    urlStr.includes('/api/auth/verify-login-otp') ||
    urlStr.includes('/api/auth/login-otp') ||
    urlStr.includes('/api/auth/signup') ||
    urlStr.includes('/api/auth/create-password-enroll');

  if (!isAuthLoginEndpoint && (res.status === 401 || res.status === 403)) {
    let message = res.status === 401 ? 'Please sign in to continue.' : 'You do not have access to this action.';
    try {
      const data = await res.clone().json();
      if (data?.detail) message = data.detail;
    } catch {}
    // A visitor who isn't signed in gets a plain request to sign in, not the server's
    // technical wording ("Missing or invalid authentication token").
    if (res.status === 401 && !token) message = 'Please sign in or create a free account to use this.';
    window.dispatchEvent(new CustomEvent('fahim:access-denied', { detail: { status: res.status, message } }));
    throw new Error(message);
  }
  return res;
}

export const api = {
  async tutorAssignmentOptions() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/tutor-assignment-options`);
    if (!res.ok) throw new Error('Could not load assignment options');
    return res.json();
  },
  async tutorAssignments() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/tutor-assignments`);
    if (!res.ok) throw new Error('Could not load mentor assignments');
    return res.json();
  },
  async setTutorAssignment(tutorId: string, childId: string, enabled: boolean) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/tutor-assignments/${encodeURIComponent(tutorId)}/${encodeURIComponent(childId)}`, { method: enabled ? 'PUT' : 'DELETE' });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not update assignment'));
    return res.json();
  },

  async adminSearchStudents(q: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/students?q=${encodeURIComponent(q)}`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load students'));
    return res.json();
  },
  async adminCreateStudent(student: { parent_email: string; name: string; grade: number; school_name?: string; gender?: string; age?: number; access_pin?: string }) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/students`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(student)
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not add student'));
    return res.json();
  },
  async adminUpdateStudent(childId: string, changes: { name?: string; grade?: number; school_name?: string; gender?: string; age?: number; access_pin?: string }) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/students/${encodeURIComponent(childId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(changes)
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not update student'));
    return res.json();
  },
  async adminDeleteStudent(childId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/students/${encodeURIComponent(childId)}`, { method: 'DELETE' });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not delete student'));
    return res.json();
  },
  async adminListParents(filters: { q?: string; students?: string; offset?: number }) {
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => { if (v !== undefined && v !== '') params.set(k, String(v)); });
    const res = await authenticatedFetch(`${API_BASE}/api/admin/parents?${params.toString()}`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load parents'));
    return res.json();
  },
  async adminGetParent(parentId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/parents/${encodeURIComponent(parentId)}`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load parent'));
    return res.json();
  },
  async adminCreateParent(parent: { email: string; password: string; full_name?: string; phone_number?: string }) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/parents`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(parent)
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not add parent'));
    return res.json();
  },
  async adminUpdateParent(parentId: string, changes: { email?: string; full_name?: string; phone_number?: string; password?: string; weekly_report_email?: boolean }) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/parents/${encodeURIComponent(parentId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(changes)
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not update parent'));
    return res.json();
  },
  async adminDeleteParent(parentId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/parents/${encodeURIComponent(parentId)}`, { method: 'DELETE' });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not delete parent'));
    return res.json();
  },
  async adminListPayments(filters: { q?: string; method?: string; status?: string; days?: number; parent_id?: string }) {
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => { if (v !== undefined && v !== '' && v !== null) params.set(k, String(v)); });
    const res = await authenticatedFetch(`${API_BASE}/api/admin/payments?${params.toString()}`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load payments'));
    return res.json();
  },
  async adminRefundPayment(receiptNumber: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/refund/${encodeURIComponent(receiptNumber)}`, { method: 'POST' });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not refund payment'));
    return res.json();
  },
  async adminMarkRefunded(receiptNumber: string, body: { method: string; reference: string }) {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/refund/${encodeURIComponent(receiptNumber)}/manual`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not mark payment as refunded'));
    return res.json();
  },
  async adminListStoredAnswers() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/stored-answers`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load stored answers'));
    return res.json();
  },
  async adminGetStoredAnswers(paperId: number) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/stored-answers/${paperId}`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load these answers'));
    return res.json();
  },
  async adminClearStoredAnswers(paperId?: number) {
    const url = paperId === undefined
      ? `${API_BASE}/api/admin/stored-answers?confirm=all`
      : `${API_BASE}/api/admin/stored-answers/${paperId}`;
    const res = await authenticatedFetch(url, { method: 'DELETE' });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not clear stored answers'));
    return res.json() as Promise<{ deleted: number }>;
  },
  async adminExport(kind: 'students' | 'parents' | 'payments', filters: Record<string, string | number | undefined> = {}) {
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => { if (v !== undefined && v !== '' && v !== null) params.set(k, String(v)); });
    const res = await authenticatedFetch(`${API_BASE}/api/admin/export/${kind}?${params.toString()}`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not export'));
    return res.json() as Promise<{ title: string; columns: string[]; rows: (string | number | null)[][] }>;
  },
  /** Page re-reading (scanned pages read again from their images): progress, books, pages. */
  async adminPageRereadStatus() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/page-reread/status`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load the re-reading progress'));
    return res.json();
  },
  async adminPageRereadBooks() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/page-reread/books`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load the books'));
    return res.json();
  },
  async adminPageRereadPages(filters: { edition_id?: string; outcome?: string; free_only?: boolean }) {
    const params = new URLSearchParams();
    if (filters.edition_id) params.set('edition_id', filters.edition_id);
    if (filters.outcome) params.set('outcome', filters.outcome);
    if (filters.free_only) params.set('free_only', 'true');
    params.set('limit', '500');
    const res = await authenticatedFetch(`${API_BASE}/api/admin/page-reread/pages?${params}`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load the pages'));
    return res.json();
  },
  async adminPageRereadPage(editionId: string, pdfPage: number) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/page-reread/${encodeURIComponent(editionId)}/${pdfPage}`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load the page'));
    return res.json();
  },
  async adminPageRereadRun(editionId: string, pdfPage: number, force = false) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/page-reread/${encodeURIComponent(editionId)}/${pdfPage}/run${force ? '?force=true' : ''}`, { method: 'POST' });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not re-read the page'));
    return res.json();
  },
  /** Re-read every page the screen lists now (same filters), in the background. */
  async adminPageRereadRunListed(body: { edition_id?: string; outcome?: string; free_only?: boolean; include_checked?: boolean; pages?: { edition_id: string; pdf_page: number }[] }) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/page-reread/run-listed`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not start re-reading'));
    return res.json();
  },
  async adminPageRereadRunState() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/page-reread/run-listed`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load the run'));
    return res.json();
  },
  async adminPageRereadRestore(editionId: string, pdfPage: number) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/page-reread/${encodeURIComponent(editionId)}/${pdfPage}/restore`, { method: 'POST' });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not restore the page'));
    return res.json();
  },
  /** Which upgrade prompts are shown, clicked and lead to payments. */
  async adminUpgradeReport(days = 30) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/upgrade-report?days=${days}`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load the upgrade report'));
    return res.json();
  },
  async adminSystemHealth() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/system-health`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load system health'));
    return res.json();
  },
  async adminContentProgress() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/content-progress`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load content progress'));
    return res.json();
  },
  async adminReadTextbookPages(editionId?: string) {
    const path = editionId ? `/api/admin/textbooks/${encodeURIComponent(editionId)}/read-pages` : '/api/admin/textbooks/read-pages';
    const res = await authenticatedFetch(`${API_BASE}${path}`, { method: 'POST' });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not start reading the pages'));
    return res.json();
  },
  async adminDraftFromBook(term?: { grade: number; term: number }) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/textbooks/draft-from-book`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(term || {}),
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not start drafting'));
    return res.json();
  },
  async adminSystemAction(action: 'check-gemini' | 'check-ai-features' | 'test-alert' | 'send-weekly-reports' | 'remove-demo-accounts') {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/system-health/${action}`, { method: 'POST' });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Action failed'));
    return res.json();
  },
  async getReportPreferences() {
    const res = await authenticatedFetch(`${API_BASE}/api/parent/report-preferences`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load report settings'));
    return res.json();
  },
  async setReportPreferences(weeklyEmail: boolean) {
    const res = await authenticatedFetch(`${API_BASE}/api/parent/report-preferences`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ weekly_email: weeklyEmail })
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not save report settings'));
    return res.json();
  },
  async adminSetStudentGrade(childId: string, grade: number) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/students/${encodeURIComponent(childId)}/grade`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ grade })
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not update grade'));
    return res.json();
  },

  // Auth
  async signup(email: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/signup`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email })
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to request signup OTP'));
    return res.json();
  },

  async verifyOtp(email: string, code: string, purpose: string = 'signup') {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/verify-otp`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, code, purpose })
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Invalid or expired OTP'));
    return res.json();
  },

  async createPasswordAndEnroll(data: {
    email: string;
    code: string;
    password: string;
    child_name: string;
    child_gender: string;
    child_age: number;
    child_school: string;
    child_grade: number;
    avatar_id?: string;
    curriculum_stream?: string;
    access_pin?: string;
  }): Promise<AuthResponse> {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/create-password-enroll`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to complete registration'));
    const authData: AuthResponse = await res.json();
    localStorage.setItem('fahim_token', authData.access_token);
    return authData;
  },

  async login(email: string, password: string): Promise<AuthResponse> {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password })
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Invalid email or password'));
    const authData: AuthResponse = await res.json();
    localStorage.setItem('fahim_token', authData.access_token);
    return authData;
  },

  async loginOtpRequest(email: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/login-otp`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email })
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to send login code'));
    return res.json();
  },

  async loginOtpVerify(email: string, code: string): Promise<AuthResponse> {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/verify-login-otp`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, code })
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Invalid or expired login code'));
    const authData: AuthResponse = await res.json();
    localStorage.setItem('fahim_token', authData.access_token);
    return authData;
  },

  async studentPinLogin(parent_email: string, pin: string, child_id?: string): Promise<AuthResponse> {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/student-pin-login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ parent_email, pin, child_id })
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Incorrect student PIN or parent email'));
    const authData: AuthResponse = await res.json();
    localStorage.setItem('fahim_token', authData.access_token);
    return authData;
  },

  async getChildren(): Promise<ChildProfile[]> {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/children`, {
      headers: { ...getAuthHeader() }
    });
    if (!res.ok) throw new Error('Failed to fetch children');
    return res.json();
  },

  async addChild(data: {
    name: string;
    gender?: string;
    age?: number;
    school_name?: string;
    default_grade?: number;
    avatar_id?: string;
    curriculum_stream?: string;
    access_pin?: string;
  }): Promise<ChildProfile> {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/children`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...getAuthHeader() },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to add child profile');
    return res.json();
  },

  async updateChild(childId: string, data: Partial<ChildProfile>): Promise<ChildProfile> {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/children/${childId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', ...getAuthHeader() },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to update child profile');
    return res.json();
  },

  // Move a child to another grade the parent has already paid for.
  async setActiveGrade(childId: string, grade: number): Promise<ChildProfile> {
    const res = await authenticatedFetch(`${API_BASE}/api/curriculum/active-grade`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ child_id: childId, grade })
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not change the grade'));
    return res.json();
  },

  async switchChild(childId: string): Promise<AuthResponse> {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/switch-child/${childId}`, {
      method: 'POST',
      headers: { ...getAuthHeader() }
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to switch child profile');
    const authData: AuthResponse = await res.json();
    localStorage.setItem('fahim_token', authData.access_token);
    return authData;
  },

  async forgotPassword(email: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/forgot-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email })
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to request password reset code');
    return res.json();
  },

  async resetPassword(email: string, code: string, new_password: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/reset-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, code, new_password })
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to reset password');
    return res.json();
  },

  async deleteAccount(): Promise<{ success: boolean; message: string }> {
    const res = await authenticatedFetch(`${API_BASE}/api/auth/account`, {
      method: 'DELETE',
      headers: { ...getAuthHeader() }
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to delete account');
    localStorage.removeItem('fahim_token');
    return res.json();
  },

  async getMe() {
    if (!localStorage.getItem('fahim_token')) return null;
    const res = await authenticatedFetch(`${API_BASE}/api/auth/me`, {
      headers: { ...getAuthHeader() }
    });
    if (!res.ok) return null;
    return res.json();
  },

  // Curriculum
  async getGrades() {
    const res = await authenticatedFetch(`${API_BASE}/api/curriculum/grades`);
    return res.json();
  },

  async getTerms(grade: number = 5, childId?: string): Promise<TermSummary[]> {
    const url = createApiUrl('/api/curriculum/terms');
    url.searchParams.append('grade', String(grade));
    if (childId) url.searchParams.append('child_id', childId);
    const res = await authenticatedFetch(url.toString());
    return res.json();
  },

  async getLessons(grade: number = 5, term: number = 1, childId?: string): Promise<LessonSummary[]> {
    const url = createApiUrl('/api/curriculum/lessons');
    url.searchParams.append('grade', String(grade));
    url.searchParams.append('term', String(term));
    if (childId) url.searchParams.append('child_id', childId);
    const res = await authenticatedFetch(url.toString());
    return res.json();
  },

  async getLessonContent(lessonId: string, childId?: string): Promise<{ lesson: any; content: LessonPackage }> {
    try {
      const url = createApiUrl(`/api/curriculum/lesson/${lessonId}`);
      if (childId) url.searchParams.append('child_id', childId);
      const res = await authenticatedFetch(url.toString());
      if (res.status === 402) {
        throw new Error('PAYMENT_REQUIRED');
      }
      if (res.ok) {
        return await res.json();
      }
    } catch (e: any) {
      if (e.message === 'PAYMENT_REQUIRED') throw e;
      // Fallback to relative path via Vite proxy
      try {
        const fallbackUrl = `/api/curriculum/lesson/${lessonId}${childId ? `?child_id=${childId}` : ''}`;
        const res2 = await authenticatedFetch(fallbackUrl);
        if (res2.status === 402) throw new Error('PAYMENT_REQUIRED');
        if (res2.ok) return await res2.json();
      } catch (e2: any) {
        if (e2.message === 'PAYMENT_REQUIRED') throw e2;
      }
      throw new Error(e.message || 'Failed to load lesson');
    }
    throw new Error('Failed to load lesson package');
  },

  // Payments
  async checkoutTerm(data: {
    child_id: string;
    grade: number;
    term: number;
    package_type?: string;
    card_number?: string;
    promo_code?: string;
  }) {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/checkout`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...getAuthHeader() },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Payment failed');
    return res.json();
  },

  async checkoutAnnual(data: {
    child_id: string;
    grade?: number;
    card_number?: string;
    promo_code?: string;
  }) {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/checkout-annual`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...getAuthHeader() },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Annual checkout failed');
    return res.json();
  },

  async redeemVoucher(data: {
    child_id: string;
    grade: number;
    code: string;
  }): Promise<VoucherRedeemResult> {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/redeem-voucher`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...getAuthHeader() },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Voucher redemption failed');
    return res.json();
  },

  async getTaxInvoice(receiptNumber: string): Promise<TaxInvoiceData> {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/invoice/${encodeURIComponent(receiptNumber)}`);
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to fetch tax invoice');
    return res.json();
  },

  async quotePayment(data: CheckoutBody): Promise<PriceQuote> {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/quote`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not price this purchase'));
    return res.json();
  },
  async startCheckout(data: CheckoutBody & { grade: number }): Promise<{
    provider: 'stripe' | 'simulated'; checkout_url?: string; receipt_number?: string;
    tax_invoice_number?: string; subscription_id?: string | null; amount_usd?: number; status?: string;
  }> {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/start-checkout`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Payment could not be started'));
    return res.json();
  },
  async mySubscriptions(): Promise<Subscription[]> {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/subscriptions`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load subscriptions'));
    return res.json();
  },
  async setAutoRenew(subscriptionId: string, renew: boolean): Promise<Subscription> {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/subscriptions/${encodeURIComponent(subscriptionId)}/${renew ? 'resume' : 'cancel'}`, { method: 'POST' });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not update the subscription'));
    return res.json();
  },
  async adminPromoCodes(): Promise<PromoCodeInfo[]> {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/promo-codes`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load promo codes'));
    return res.json();
  },
  async adminSavePromoCode(id: string | null, data: Partial<PromoCodeInfo>): Promise<PromoCodeInfo> {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/promo-codes${id ? `/${encodeURIComponent(id)}` : ''}`, {
      method: id ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not save the promo code'));
    return res.json();
  },
  async adminSubscriptions(): Promise<Subscription[]> {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/subscriptions`);
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Could not load subscriptions'));
    return res.json();
  },
  async getReceipts(childId: string): Promise<PaymentReceipt[]> {
    const res = await authenticatedFetch(`${API_BASE}/api/payments/receipts?child_id=${childId}`);
    if (!res.ok) throw new Error('Failed to load transaction history');
    return res.json();
  },

  // Attempts
  async submitAttempt(data: {
    child_id: string;
    lesson_id: string;
    activity_id: string;
    path_type: string;
    user_answer: any;
    lesson_version_id?: string;
  }) {
    const res = await authenticatedFetch(`${API_BASE}/api/attempts/submit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    return res.json();
  },

  async getMistakes(childId: string): Promise<MistakeEntry[]> {
    const res = await authenticatedFetch(`${API_BASE}/api/attempts/mistakes?child_id=${childId}`);
    return res.json();
  },

  async resolveMistake(mistakeId: number) {
    const res = await authenticatedFetch(`${API_BASE}/api/attempts/mistakes/${mistakeId}/resolve`, {
      method: 'POST'
    });
    return res.json();
  },

  // Tutor
  async submitForTutor(data: {
    child_id: string;
    lesson_id: string;
    activity_id: string;
    submission_type: string;
    content_text?: string;
    audio_url?: string;
  }) {
    const res = await authenticatedFetch(`${API_BASE}/api/tutor/submit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    return res.json();
  },

  async getTutorQueue(statusFilter: string = 'all') {
    const res = await authenticatedFetch(`${API_BASE}/api/tutor/queue?status_filter=${statusFilter}`);
    return res.json();
  },

  async reviewTutorSubmission(data: {
    submission_id: string;
    tutor_score: number;
    tutor_feedback: string;
  }) {
    const res = await authenticatedFetch(`${API_BASE}/api/tutor/review`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    return res.json();
  },

  // Parent Dashboard
  async getParentDashboard(childId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/parent/dashboard/${childId}`);
    return res.json();
  },

  // Textbook OCR Reader & Coverage
  async getCoverageReport() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/coverage-report`);
    return res.json();
  },

  /** A book page for Read & Decode. Pages outside the free first chapter need the term unlocked:
   *  those fail with an error whose `status` is 402. */
  async getOcrPage(pdfPage: number, editionId?: string, childId?: string) {
    const params = new URLSearchParams();
    if (editionId) params.set('edition_id', editionId);
    if (childId) params.set('child_id', childId);
    const query = params.toString() ? `?${params}` : '';
    const res = await authenticatedFetch(`${API_BASE}/api/admin/ocr-page/${pdfPage}${query}`);
    if (res.status === 402) {
      const data = await res.json().catch(() => ({}));
      throw Object.assign(new Error(typeof data?.detail === 'string' ? data.detail : 'This page is locked'), { status: 402 });
    }
    return res.json();
  },

  /** Read & Decode: the PDF pages of a book's free first chapter. */
  async getReaderFreePages(editionId: string): Promise<number[]> {
    const res = await fetch(`${API_BASE}/api/curriculum/reader/free-pages?edition_id=${encodeURIComponent(editionId)}`);
    if (!res.ok) return [];
    const data = await res.json().catch(() => ({}));
    return Array.isArray(data?.pages) ? data.pages : [];
  },

  /** Stored Arabic–English word matches with one status, for teacher review (admins and tutors). */
  async listAlignmentsForReview(status: string, q = '', offset = 0) {
    const params = new URLSearchParams({ status, q, offset: String(offset), limit: '20' });
    const res = await authenticatedFetch(`${API_BASE}/api/admin/alignments?${params}`);
    if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail || 'Could not load word matches');
    return res.json();
  },

  /** Approve (optionally with edited matches), reject, or regenerate one sentence's word matches. */
  async reviewAlignment(id: string, action: 'approve' | 'reject' | 'regenerate', chunks?: { ar: number[]; en: number[] }[]) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/alignments/${encodeURIComponent(id)}/review`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(chunks ? { action, chunks } : { action }),
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new Error(data?.detail || 'Could not save the review');
    return data;
  },

  /** Arabic–English matching chunks for the lines of a textbook page: [{ar, en, chunks}]. */
  async getPageAlignments(pdfPage: number, editionId?: string, childId?: string): Promise<{ ar: string; en: string; chunks: { ar: number[]; en: number[] }[] }[]> {
    const params = new URLSearchParams();
    if (editionId) params.set('edition_id', editionId);
    if (childId) params.set('child_id', childId);
    const query = params.toString() ? `?${params}` : '';
    const res = await authenticatedFetch(`${API_BASE}/api/curriculum/page-alignments/${pdfPage}${query}`);
    if (!res.ok) return [];
    const data = await res.json();
    return Array.isArray(data?.lines) ? data.lines : [];
  },

  async solveQuestion(questionAr: string, contextAr?: string, grade?: number) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/solve-question`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question_ar: questionAr, context_ar: contextAr, grade: grade || 6 })
    });
    if (!res.ok) throw new Error('Failed to solve question');
    return res.json();
  },
  async getQualityReport() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/quality-report`);
    if (!res.ok) throw new Error('Failed to load quality report');
    return res.json();
  },

  async getCurriculumReview(term?: number, grade?: number) {
    const params = new URLSearchParams();
    if (term) params.append('term', String(term));
    if (grade) params.append('grade', String(grade));
    const query = params.toString() ? `?${params.toString()}` : '';
    const res = await authenticatedFetch(`${API_BASE}/api/admin/curriculum-review${query}`);
    return res.json();
  },

  async updateCurriculumStatus(lessonId: string, status: 'content_pending' | 'published') {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/curriculum-review/${lessonId}/status?status=${status}`, { method: 'PUT' });
    return jsonOrThrow(res);
  },

  async uploadCurriculumPdf(file: File, grade?: number, term?: number, startPage: number = 1, pageCount?: number) {
    const body = new FormData();
    body.append('file', file);
    if (grade !== undefined) body.append('grade', grade.toString());
    if (term !== undefined) body.append('term', term.toString());
    if (startPage !== undefined) body.append('start_page', startPage.toString());
    if (pageCount !== undefined) body.append('page_count', pageCount.toString());
    const res = await authenticatedFetch(`${API_BASE}/api/admin/curriculum-upload`, { method: 'POST', body });
    return res.json();
  },

  async startContentDrafts(grade: number, term: number, lessonIds?: string[], overwrite = false) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/content-drafts`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ grade, term, lesson_ids: lessonIds, overwrite }),
    });
    return jsonOrThrow(res);
  },

  /** Smart Study Booklets written by AI: each chapter of a grade/term with its booklet status. */
  async getBooklets(grade: number, term: number) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/booklets?grade=${grade}&term=${term}`);
    return jsonOrThrow(res);
  },

  async writeBooklets(grade: number, term: number, lessonIds?: string[], overwrite = false) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/booklets/write`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ grade, term, lesson_ids: lessonIds, overwrite }),
    });
    return jsonOrThrow(res);
  },

  async getBookletDraft(draftId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/booklets/drafts/${encodeURIComponent(draftId)}`);
    return jsonOrThrow(res);
  },

  async reviewBookletDraft(draftId: string, action: 'publish' | 'unpublish' | 'reject', note = '') {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/booklets/drafts/${encodeURIComponent(draftId)}/${action}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ note }),
    });
    return jsonOrThrow(res);
  },

  async getLessonVersions(lessonId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/lessons/${encodeURIComponent(lessonId)}/versions`);
    return jsonOrThrow(res);
  },

  async getLessonVersion(lessonId: string, versionId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/lessons/${encodeURIComponent(lessonId)}/versions/${encodeURIComponent(versionId)}`);
    return jsonOrThrow(res);
  },

  async reviewLessonVersion(lessonId: string, versionId: string, action: 'approve' | 'publish') {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/lessons/${encodeURIComponent(lessonId)}/versions/${encodeURIComponent(versionId)}/${action}`, { method: 'POST' });
    return jsonOrThrow(res);
  },

  /** Word meanings waiting for (or done with) a teacher's review. */
  async getWordGlossQueue(status: 'pending' | 'reviewed' | 'all', q = '', offset = 0, limit = 50) {
    const params = new URLSearchParams({ status, q, offset: String(offset), limit: String(limit) });
    const res = await authenticatedFetch(`${API_BASE}/api/admin/word-glosses?${params.toString()}`);
    return jsonOrThrow(res);
  },

  /** A teacher approves, corrects or rejects a word's English meaning. */
  async reviewWordGloss(body: { word: string; action: 'approve' | 'correct' | 'reject'; translation?: string;
    part_of_speech?: string; note?: string; current?: string; source?: string }) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/word-glosses/review`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    return jsonOrThrow(res);
  },

  /** A teacher's check of a textbook page's text against its scan, with an optional corrected text. */
  async teacherReviewPage(editionId: string, pdfPage: number, note: string, correctedText?: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/pages/${encodeURIComponent(editionId)}/${pdfPage}/teacher-review`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ note, corrected_text: correctedText ?? null }),
    });
    return jsonOrThrow(res);
  },

  /** Approve several textbook pages at once (each checked against its scan). */
  async teacherReviewPages(pages: { edition_id: string; pdf_page: number }[], note: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/pages/teacher-review`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pages, note }),
    });
    return jsonOrThrow(res);
  },

  /** A teacher's sign-off that a version's Arabic, meanings and examples were checked. */
  async teacherReviewLessonVersion(lessonId: string, versionId: string, note: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/lessons/${encodeURIComponent(lessonId)}/versions/${encodeURIComponent(versionId)}/teacher-review`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ note }),
    });
    return jsonOrThrow(res);
  },

  async getTask(taskId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/tasks/${taskId}`);
    if (res.status === 404) return { status: 'missing' };
    if (!res.ok) throw new Error('Failed to fetch task status');
    return res.json();
  },

  // Admin Scaling
  async adminAddTerm(data: any) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/add-term`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    return res.json();
  },

  async adminAddClass(data: any) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/add-class`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    return res.json();
  },

  async adminAddLesson(data: any) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/add-lesson`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    return res.json();
  },

  // Ask Fahim AI
  async askFahim(question: string, contextLessonId?: string, childId?: string, grade?: number) {
    const res = await authenticatedFetch(`${API_BASE}/api/ai/ask-fahim`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, context_lesson_id: contextLessonId, child_id: childId, grade })
    });
    return res.json();
  },

  // Homework helper: explains a worksheet with hints; answers stay on the server.
  async scanHomework(data: { file_base64: string; mime_type: string; file_name?: string; grade?: number; child_id?: string }) {
    const res = await authenticatedFetch(`${API_BASE}/api/ai/homework/scan`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Fahim could not read this worksheet'));
    return res.json();
  },

  async checkHomeworkAnswer(data: {
    scan_id: string; question_number: string; answer_text?: string;
    answer_image_base64?: string; answer_image_type?: string; child_id?: string;
  }) {
    const res = await authenticatedFetch(`${API_BASE}/api/ai/homework/check`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
    });
    if (!res.ok) throw new Error(await parseErrorDetail(res, 'Fahim could not check this answer'));
    return res.json();
  },

  async solveQuestionPaper(data: {
    paper_title?: string;
    document_base64?: string;
    mime_type?: string;
    text_content?: string;
    grade?: number;
    term?: number;
    child_id?: string;
    force_escalation?: boolean;
  }) {
    const res = await authenticatedFetch(`${API_BASE}/api/ai/solve-question-paper`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...getAuthHeader() },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to process question paper');
    return res.json();
  },

  async evaluateSpeech(data: {
    target_phrase: string;
    spoken_text?: string;
    audio_base64?: string;
    child_id?: string;
    lesson_id?: string;
    phoneme_targets?: string[];
  }): Promise<SpeechEvaluationResult> {
    const res = await authenticatedFetch(`${API_BASE}/api/audio/evaluate-speech`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...getAuthHeader() },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to evaluate speech');
    return res.json();
  },

  // Onboarding & Baseline Diagnostic
  async getDiagnosticQuestions(grade: number = 5, stream?: string): Promise<{ success: boolean; count: number; questions: DiagnosticQuestion[] }> {
    const streamParam = stream ? `&stream=${encodeURIComponent(stream)}` : '';
    const res = await authenticatedFetch(`${API_BASE}/api/curriculum/diagnostic-questions?grade=${grade}${streamParam}`);
    if (!res.ok) throw new Error('Failed to load diagnostic questions');
    return res.json();
  },

  async submitDiagnostic(childId: string, answers: Record<string, number>): Promise<DiagnosticResult> {
    const res = await authenticatedFetch(`${API_BASE}/api/curriculum/submit-diagnostic`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ child_id: childId, answers })
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to submit diagnostic assessment');
    return res.json();
  },

  async getLearningPlan(childId: string): Promise<{
    success: boolean;
    child_id: string;
    child_name: string;
    diagnostic_completed: boolean;
    diagnostic_level: string;
    diagnostic_score: number;
    learning_plan: LearningPlan;
  }> {
    const res = await authenticatedFetch(`${API_BASE}/api/curriculum/learning-plan/${childId}`);
    if (!res.ok) throw new Error('Failed to load learning plan');
    return res.json();
  },

  async updateOnboardingProfile(data: {
    child_id: string;
    name?: string;
    gender?: string;
    age?: number;
    school_name?: string;
    default_grade?: number;
    selected_term?: number;
    avatar_id?: string;
    curriculum_stream?: string;
    access_pin?: string;
  }): Promise<{ success: boolean; message: string; child: ChildProfile }> {
    const res = await authenticatedFetch(`${API_BASE}/api/curriculum/onboarding-profile`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Failed to update onboarding profile');
    return res.json();
  },

  // ---------------------------------------------------------
  // CORE LEARNING & TUTORING MODULES (ركائز التعلم الذكي)
  // ---------------------------------------------------------

  // 3.1 Socratic AI Learn
  async socraticLearn(data: {
    topic: string;
    student_input: string;
    conversation_history?: Array<{ sender: string; text: string }>;
    grade?: number;
    child_id?: string;
  }) {
    const res = await authenticatedFetch(`${API_BASE}/api/ai/socratic-learn`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error('Failed to connect to Socratic AI Mentor');
    return res.json();
  },

  // 3.3 Malazim Study Booklets
  async getMalazim(lessonId: string = 'lesson_01_ball_games', childId?: string, grade?: number) {
    const params = new URLSearchParams();
    if (childId) params.append('child_id', childId);
    if (grade) params.append('grade', String(grade));
    const query = params.toString() ? `?${params.toString()}` : '';
    const res = await authenticatedFetch(`${API_BASE}/api/modules/malazim/${lessonId}${query}`);
    if (!res.ok) throw new Error('Failed to load study booklet');
    return res.json();
  },

  async checkSentence(lessonId: string, activityId: string, answer: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/sentences/${lessonId}/check`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ activity_id: activityId, answer })
    });
    if (!res.ok) throw new Error('Unable to check sentence');
    return res.json();
  },

  async checkBookletAnswer(lessonId: string, sectionId: string, answer: number, childId?: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/malazim/${lessonId}/check`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ section_id: sectionId, answer, child_id: childId })
    });
    if (!res.ok) throw new Error('Unable to check answer. Please try again.');
    return res.json();
  },

  // 3.4 Microlearning Capsules
  async listCapsules(childId?: string, grade?: number) {
    const params = new URLSearchParams();
    if (childId) params.append('child_id', childId);
    if (grade) params.append('grade', String(grade));
    const query = params.toString() ? `?${params.toString()}` : '';
    const res = await authenticatedFetch(`${API_BASE}/api/modules/capsules${query}`);
    if (!res.ok) throw new Error('Failed to load learning capsules');
    return res.json();
  },

  /** Foundation to Basic Arabic: stages A-D with their lessons, activities and quizzes. */
  /** Feedback from the Feedback button (visitors too). */
  async sendFeedback(body: { comment: string; category: string; page: string; child_id?: string; grade?: number; contact_email?: string }) {
    const res = await authenticatedFetch(`${API_BASE}/api/feedback`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    return jsonOrThrow(res);
  },
  /** Admin: saved English of textbook lines (search by Arabic or English). */
  async adminTranslations(q: string, source: '' | 'teacher' | 'machine', offset = 0) {
    const params = new URLSearchParams({ q, source, limit: '50', offset: String(offset) });
    const res = await authenticatedFetch(`${API_BASE}/api/admin/translations?${params}`);
    return jsonOrThrow(res);
  },
  async adminCorrectTranslation(key: string, english: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/translations/${encodeURIComponent(key)}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ english }),
    });
    return jsonOrThrow(res);
  },
  async adminUndoTranslation(key: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/translations/${encodeURIComponent(key)}/undo`, { method: 'POST' });
    return jsonOrThrow(res);
  },
  /** Admin: feedback sent from the app, newest first. */
  async adminFeedback(status: '' | 'new' | 'fixed') {
    const res = await authenticatedFetch(`${API_BASE}/api/feedback?limit=200${status ? `&status=${status}` : ''}`);
    return jsonOrThrow(res);
  },
  async adminFeedbackStatus(id: string, status: 'new' | 'fixed') {
    const res = await authenticatedFetch(`${API_BASE}/api/feedback/${encodeURIComponent(id)}/status`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status }),
    });
    return jsonOrThrow(res);
  },

  async getFoundation() {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/foundation`);
    return jsonOrThrow(res);
  },

  /** The Foundation lessons a learner has finished (kept on the account). */
  async getFoundationProgress(childId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/foundation/progress?child_id=${encodeURIComponent(childId)}`);
    return jsonOrThrow(res);
  },

  /** The learner's Foundation certificates (earned, and progress towards the others). */
  async getFoundationCertificates(childId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/foundation/certificates?child_id=${encodeURIComponent(childId)}`);
    return jsonOrThrow(res);
  },

  /** Record finished Foundation lessons on the account; returns every finished lesson. */
  async saveFoundationProgress(childId: string, lessonIds: string[]) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/foundation/progress`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ child_id: childId, lesson_ids: lessonIds }),
    });
    return jsonOrThrow(res);
  },

  /** For each Foundation lesson, the chapters of this class that teach the same rule. */
  async getFoundationTextbookLinks(grade: number) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/foundation/textbook-links?grade=${grade}`);
    return jsonOrThrow(res);
  },

  /** A Foundation lesson explained in a parent's language (hi, ml or ur); AI-translated once, then saved. */
  async getFoundationExplanation(lessonId: string, lang: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/foundation/lessons/${encodeURIComponent(lessonId)}/explain?lang=${encodeURIComponent(lang)}`);
    return jsonOrThrow(res);
  },

  /** Admin: the Foundation recording script with what is recorded so far. */
  async adminListRecordings() {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/audio-recordings`);
    return jsonOrThrow(res);
  },

  async adminSaveRecording(text: string, file: Blob, fileName: string, speaker = '') {
    const body = new FormData();
    body.append('text', text);
    body.append('speaker', speaker);
    body.append('file', file, fileName);
    const res = await authenticatedFetch(`${API_BASE}/api/admin/audio-recordings`, { method: 'POST', body });
    return jsonOrThrow(res);
  },

  async adminDeleteRecording(recordingId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/admin/audio-recordings/${encodeURIComponent(recordingId)}`, { method: 'DELETE' });
    return jsonOrThrow(res);
  },

  async getMindmaps(grade: number, term: number = 1) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/mindmaps?grade=${grade}&term=${term}`);
    if (!res.ok) throw new Error('Failed to load mindmaps');
    return res.json();
  },

  /** One chapter's grammar rules (Mindmaps flowchart and rules tree); source 'grade' = its grade's rules. */
  async getChapterGrammar(lessonId: string, childId?: string) {
    const query = childId ? `?child_id=${encodeURIComponent(childId)}` : '';
    const res = await authenticatedFetch(`${API_BASE}/api/modules/mindmaps/grammar/${encodeURIComponent(lessonId)}${query}`);
    return jsonOrThrow(res);
  },

  async getCapsule(capsuleId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/capsules/${capsuleId}`);
    if (!res.ok) throw new Error('Failed to load capsule details');
    return res.json();
  },

  /** answers: the chosen option per quiz question ({"0": 1, ...}); the server scores them. */
  async completeCapsule(capsuleId: string, data: { child_id: string; answers: Record<string, number>; score?: number; time_spent_seconds?: number }) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/capsules/${capsuleId}/complete`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    return jsonOrThrow(res);
  },

  // 3.5 Adaptive Assessments & Exam Simulation
  async getAdaptiveAssessment(lessonId: string = 'lesson_01_ball_games', childId?: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/assessments/adaptive/${lessonId}${childId ? `?child_id=${encodeURIComponent(childId)}` : ''}`);
    if (!res.ok) throw new Error('Failed to load adaptive assessment');
    return res.json();
  },

  async getExamSimulation(grade: number = 5, term: number = 1, childId?: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/assessments/exam-simulation/${grade}/${term}${childId ? `?child_id=${encodeURIComponent(childId)}` : ''}`);
    return jsonOrThrow(res);
  },

  async submitExamSimulation(data: {
    child_id: string;
    grade: number;
    term: number;
    answers: Record<string, number>;
    time_taken_seconds: number;
    session_id?: string;
  }) {
    const res = await authenticatedFetch(`${API_BASE}/api/modules/assessments/submit-exam`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error('Failed to evaluate exam simulation');
    return res.json();
  },

  // 4.1 Mastery Tracking & Knowledge Gap Heatmap
  async getMasteryHeatmap(childId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/mastery/heatmap/${childId}`);
    if (!res.ok) throw new Error('Failed to load mastery heatmap');
    return res.json();
  },

  async getGapReviewSession(childId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/mastery/review-session/${childId}`);
    if (!res.ok) throw new Error('Failed to load gap review session');
    return res.json();
  },

  async recordDrillAnswer(data: {
    child_id: string;
    concept_key: string;
    question_id: string;
    selected_index: number;
    is_correct: boolean;
  }) {
    const res = await authenticatedFetch(`${API_BASE}/api/mastery/record-drill`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error('Failed to record drill answer');
    return res.json();
  },

  // 4.2 Parent Supervision Dashboard: Weekly Digest & Actionable Guidance
  async getWeeklyDigest(childId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/parent/weekly-digest/${childId}`);
    if (!res.ok) throw new Error('Failed to load weekly digest');
    return res.json();
  },

  async sendWeeklyDigest(childId: string, data: { channel: string; recipient_email?: string }) {
    const res = await authenticatedFetch(`${API_BASE}/api/parent/send-digest/${childId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error('Failed to dispatch weekly digest');
    return res.json();
  },

  async getActionableGuidance(childId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/parent/actionable-guidance/${childId}`);
    if (!res.ok) throw new Error('Failed to load actionable parent guidance');
    return res.json();
  },

  // 4.3 Gamification & Motivation
  async getGamificationProfile(childId: string) {
    const res = await authenticatedFetch(`${API_BASE}/api/gamification/profile/${childId}`);
    if (!res.ok) throw new Error('Failed to load gamification profile');
    return res.json();
  },

  async getLeaderboard(grade: number = 5, schoolName?: string, currentChildId?: string) {
    const url = createApiUrl('/api/gamification/leaderboard');
    url.searchParams.append('grade', String(grade));
    if (schoolName) url.searchParams.append('school_name', schoolName);
    if (currentChildId) url.searchParams.append('current_child_id', currentChildId);
    const res = await authenticatedFetch(url.toString());
    if (!res.ok) throw new Error('Failed to load leaderboard');
    return res.json();
  },

  async awardXP(data: { child_id: string; activity_type: string; xp_amount: number; reason?: string }) {
    const res = await authenticatedFetch(`${API_BASE}/api/gamification/award-xp`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error('Failed to award XP');
    return res.json();
  }
};


