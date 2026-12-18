import React from 'react';
import { AlertCircle, ShieldCheck } from 'lucide-react';
import { getGoogleLoginUrl } from '../services/api';

interface LoginPageProps {
  errorCode: string | null;
}

const AUTH_ERROR_MESSAGES: Record<string, string> = {
  not_registered:
    'Akun Google ini belum terdaftar di sistem Beesa. Hubungi Eksekutif untuk mendaftarkan email Anda.',
  inactive:
    'Akun Anda sedang dinonaktifkan. Hubungi Eksekutif untuk mengaktifkan kembali akses Anda.',
  cancelled: 'Proses masuk dengan Google dibatalkan.',
  account_mismatch:
    'Identitas akun Google tidak cocok dengan akun terdaftar sebelumnya. Hubungi Eksekutif.',
  oauth_state:
    'Sesi verifikasi login kedaluwarsa atau tidak valid. Silakan coba masuk kembali.',
  oauth_failed:
    'Gagal menghubungi layanan login Google. Silakan coba beberapa saat lagi.',
  not_configured:
    'Login Google belum dikonfigurasi pada server ini.',
  session_expired:
    'Sesi login Anda telah berakhir atau akses akun berubah. Silakan masuk kembali.',
};

export const LoginPage: React.FC<LoginPageProps> = ({ errorCode }) => {
  const errorMessage = errorCode
    ? AUTH_ERROR_MESSAGES[errorCode] ??
      'Terjadi kendala saat proses login. Silakan coba kembali.'
    : null;

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-beesa-canvas px-4 py-10 font-sans text-beesa-ink">
      <div className="w-full max-w-md overflow-hidden rounded-[2px] border border-beesa-border bg-beesa-surface shadow-sm">
        <div className="flex items-center justify-center border-b border-beesa-slate bg-beesa-slate-deep px-6 py-6 text-white">
          <div className="inline-flex items-center gap-2.5">
            <img
              src="/beesa/logo.webp"
              alt="Beesa"
              className="block h-10 w-10 shrink-0 object-contain"
            />
            <span className="font-brand text-[23px] font-normal leading-none tracking-[0.04em] text-white">
              Beesa<span className="text-beesa-amber-bright">.</span>
            </span>
          </div>
        </div>

        <div className="space-y-5 px-6 py-6">
          <h1 className="text-center text-[20px] font-semibold tracking-tight text-beesa-ink">
            Dashboard Operasional
          </h1>

          {errorMessage && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-[2px] border border-rose-300 bg-rose-50 px-3.5 py-3 text-xs text-rose-900"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0 text-rose-700"
                strokeWidth={1.8}
              />
              <span>{errorMessage}</span>
            </div>
          )}

          <a
            href={getGoogleLoginUrl()}
            className="flex w-full items-center justify-center gap-3 rounded-[2px] border border-beesa-slate bg-beesa-slate-deep px-4 py-3 text-sm font-semibold text-white transition hover:bg-beesa-slate focus:outline-none focus:ring-2 focus:ring-beesa-amber focus:ring-offset-1"
          >
            <svg
              aria-hidden="true"
              className="h-4 w-4 shrink-0"
              viewBox="0 0 24 24"
            >
              <path
                fill="#EA4335"
                d="M12 10.2v3.9h5.5c-.2 1.2-1.5 3.6-5.5 3.6-3.3 0-6-2.7-6-6s2.7-6 6-6c1.9 0 3.1.8 3.9 1.5l2.7-2.6C16.9 3 14.7 2 12 2 6.5 2 2 6.5 2 12s4.5 10 10 10c5.8 0 9.6-4.1 9.6-9.8 0-.7-.1-1.2-.2-2H12z"
              />
              <path
                fill="#34A853"
                d="M3.2 7.3l3.2 2.4C7.3 7.5 9.5 6 12 6c1.9 0 3.1.8 3.9 1.5l2.7-2.6C16.9 3 14.7 2 12 2 8.1 2 4.8 4.2 3.2 7.3z"
              />
              <path
                fill="#FBBC05"
                d="M12 22c2.6 0 4.9-.9 6.5-2.4l-3-2.5c-.8.6-1.9 1-3.5 1-3.9 0-5.2-2.3-5.5-3.5l-3.2 2.5C4.9 20 8.2 22 12 22z"
              />
              <path
                fill="#4285F4"
                d="M21.6 12.2c0-.7-.1-1.2-.2-2H12v3.9h5.5c-.3 1.3-1.1 2.4-2.1 3.1l3 2.5c1.8-1.6 3.2-4.1 3.2-7.5z"
              />
            </svg>
            <span>Masuk dengan Google</span>
          </a>

          <div className="flex items-center justify-center gap-2 rounded-[2px] border border-beesa-border bg-beesa-surface-alt px-3.5 py-2.5 text-[11px] leading-relaxed text-beesa-muted">
            <ShieldCheck
              className="h-4 w-4 shrink-0 text-beesa-amber"
              strokeWidth={1.7}
            />
            <span>Khusus akun tim Kopibara</span>
          </div>
        </div>
      </div>
    </div>
  );
};
