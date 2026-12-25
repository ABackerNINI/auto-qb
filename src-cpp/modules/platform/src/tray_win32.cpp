#include "auto_qb/platform/tray.hpp"

#include <future>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include <windows.h>
#include <shellapi.h>

namespace auto_qb::platform {
namespace {

constexpr UINT kTrayCallback = WM_APP + 1;
constexpr UINT kRefreshMessage = WM_APP + 2;
constexpr wchar_t kWindowClass[] = L"AutoQbTrayWindow";

std::wstring to_wide(const std::string& value) {
    if (value.empty()) return {};
    const int length = MultiByteToWideChar(
        CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0);
    std::wstring result(static_cast<std::size_t>(length), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, value.data(),
                        static_cast<int>(value.size()), result.data(), length);
    return result;
}

class Win32TrayBackend final : public TrayBackend {
public:
    bool start(const TrayState& initial) override {
        {
            std::lock_guard<std::mutex> lock(state_mutex_);
            state_ = initial;
        }
        ready_ = std::make_shared<std::promise<bool>>();
        std::future<bool> ready = ready_->get_future();
        thread_ = std::thread([this] { run(); });
        return ready.get();
    }

    void stop() override {
        if (hwnd_) PostMessageW(hwnd_, WM_CLOSE, 0, 0);
        if (thread_.joinable()) thread_.join();
        hwnd_ = nullptr;
        if (mutex_) {
            CloseHandle(mutex_);
            mutex_ = nullptr;
        }
    }

    bool update_tooltip(const std::string& tooltip) override {
        {
            std::lock_guard<std::mutex> lock(state_mutex_);
            state_.tooltip = tooltip;
        }
        if (hwnd_) PostMessageW(hwnd_, kRefreshMessage, 0, 0);
        return true;
    }

    void show_context_menu() {
        HMENU menu = CreatePopupMenu();
        if (!menu) return;
        for (const TrayMenuItem& item : menu_items()) {
            if (item.separator) {
                AppendMenuW(menu, MF_SEPARATOR, 0, nullptr);
            } else {
                UINT flags = MF_STRING;
                if (item.checked) flags |= MF_CHECKED;
                if (!item.enabled) flags |= MF_GRAYED;
                const std::wstring label = to_wide(item.label);
                AppendMenuW(menu, flags, static_cast<UINT_PTR>(item.id),
                            label.c_str());
            }
        }
        POINT point{};
        GetCursorPos(&point);
        SetForegroundWindow(hwnd_);
        const int command = TrackPopupMenu(
            menu, TPM_RETURNCMD | TPM_RIGHTBUTTON, point.x, point.y, 0,
            hwnd_, nullptr);
        PostMessageW(hwnd_, WM_NULL, 0, 0);
        DestroyMenu(menu);
        if (command) this->command(command);
    }

private:
    static LRESULT CALLBACK window_proc(HWND hwnd, UINT message,
                                        WPARAM w_param, LPARAM l_param) {
        auto* self = reinterpret_cast<Win32TrayBackend*>(
            GetWindowLongPtrW(hwnd, GWLP_USERDATA));
        if (message == WM_DESTROY) {
            if (self) self->remove_icon();
            PostQuitMessage(0);
            return 0;
        }
        if (!self) return DefWindowProcW(hwnd, message, w_param, l_param);

        if (message == kTrayCallback) {
            switch (LOWORD(l_param)) {
                case WM_LBUTTONUP:
                    self->emit(TrayEvent::LeftClick);
                    break;
                case WM_LBUTTONDBLCLK:
                    self->emit(TrayEvent::DoubleClick);
                    break;
                case WM_RBUTTONUP:
                    self->show_context_menu();
                    break;
            }
            return 0;
        }
        if (message == kRefreshMessage) {
            self->refresh_icon();
            return 0;
        }
        if (message == WM_COMMAND) {
            self->command(LOWORD(w_param));
            return 0;
        }
        return DefWindowProcW(hwnd, message, w_param, l_param);
    }

    void run() {
        mutex_ = CreateMutexW(nullptr, FALSE, L"Local\\AutoQbTray");
        if (!mutex_ || GetLastError() == ERROR_ALREADY_EXISTS) {
            if (mutex_) {
                CloseHandle(mutex_);
                mutex_ = nullptr;
            }
            ready_->set_value(false);
            return;
        }

        HINSTANCE instance = GetModuleHandleW(nullptr);
        WNDCLASSW window_class{};
        window_class.lpfnWndProc = &Win32TrayBackend::window_proc;
        window_class.hInstance = instance;
        window_class.lpszClassName = kWindowClass;
        window_class.style = CS_DBLCLKS;
        if (!RegisterClassW(&window_class) &&
            GetLastError() != ERROR_CLASS_ALREADY_EXISTS) {
            ready_->set_value(false);
            return;
        }

        hwnd_ = CreateWindowExW(
            0, kWindowClass, L"", 0, 0, 0, 0, 0, HWND_MESSAGE, nullptr,
            instance, nullptr);
        if (!hwnd_) {
            ready_->set_value(false);
            return;
        }
        SetWindowLongPtrW(hwnd_, GWLP_USERDATA,
                           reinterpret_cast<LONG_PTR>(this));
        if (!add_icon()) {
            DestroyWindow(hwnd_);
            ready_->set_value(false);
            return;
        }

        ready_->set_value(true);
        MSG message{};
        while (GetMessageW(&message, nullptr, 0, 0) > 0) {
            TranslateMessage(&message);
            DispatchMessageW(&message);
        }
    }

    HICON load_icon() {
        std::wstring path;
        {
            std::lock_guard<std::mutex> lock(state_mutex_);
            path = to_wide(state_.icon_path);
        }
        HICON icon = nullptr;
        if (!path.empty()) {
            icon = static_cast<HICON>(LoadImageW(
                nullptr, path.c_str(), IMAGE_ICON, 0, 0,
                LR_LOADFROMFILE | LR_DEFAULTSIZE));
        }
        return icon ? icon : LoadIconW(nullptr, MAKEINTRESOURCEW(32512));
    }

    NOTIFYICONDATAW notify_data(UINT flags) {
        std::wstring tooltip;
        {
            std::lock_guard<std::mutex> lock(state_mutex_);
            tooltip = to_wide(state_.tooltip);
        }
        NOTIFYICONDATAW data{};
        data.cbSize = sizeof(data);
        data.hWnd = hwnd_;
        data.uID = 1;
        data.uFlags = flags;
        data.uCallbackMessage = kTrayCallback;
        data.hIcon = icon_;
        wcsncpy_s(data.szTip, tooltip.c_str(), _TRUNCATE);
        return data;
    }

    bool add_icon() {
        icon_ = load_icon();
        NOTIFYICONDATAW data = notify_data(NIF_MESSAGE | NIF_ICON | NIF_TIP);
        if (!Shell_NotifyIconW(NIM_ADD, &data)) {
            if (icon_) DestroyIcon(icon_);
            icon_ = nullptr;
            return false;
        }
        return true;
    }

    void refresh_icon() {
        if (!icon_) icon_ = load_icon();
        NOTIFYICONDATAW data = notify_data(NIF_ICON | NIF_TIP);
        Shell_NotifyIconW(NIM_MODIFY, &data);
    }

    void remove_icon() {
        if (hwnd_) {
            NOTIFYICONDATAW data{};
            data.cbSize = sizeof(data);
            data.hWnd = hwnd_;
            data.uID = 1;
            Shell_NotifyIconW(NIM_DELETE, &data);
        }
        if (icon_) {
            DestroyIcon(icon_);
            icon_ = nullptr;
        }
    }

    HWND hwnd_ = nullptr;
    HICON icon_ = nullptr;
    HANDLE mutex_ = nullptr;
    std::thread thread_;
    std::shared_ptr<std::promise<bool>> ready_;
    std::mutex state_mutex_;
    TrayState state_;
};

}  // namespace

std::unique_ptr<TrayBackend> make_tray_backend() {
    return std::make_unique<Win32TrayBackend>();
}

}  // namespace auto_qb::platform
