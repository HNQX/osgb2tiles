#pragma once

#include <atomic>
#include <chrono>
#include <string>
#include <cstdio>
#include <ctime>
#include <mutex>

// 终端颜色（ANSI，Windows 10+ 支持）
#ifdef _WIN32
#  define LOG_RESET  ""
#  define LOG_RED    ""
#  define LOG_YELLOW ""
#  define LOG_GREEN  ""
#  define LOG_CYAN   ""
#else
#  define LOG_RESET  "\033[0m"
#  define LOG_RED    "\033[31m"
#  define LOG_YELLOW "\033[33m"
#  define LOG_GREEN  "\033[32m"
#  define LOG_CYAN   "\033[36m"
#endif

enum class LogLevel { DEBUG = 0, INFO, WARN, ERROR };

class Logger {
public:
    static Logger& instance() {
        static Logger inst;
        return inst;
    }

    void setLevel(LogLevel lvl) { level_.store(lvl, std::memory_order_relaxed); }
    void setVerbose(bool v) {
        setLevel(v ? LogLevel::DEBUG : LogLevel::INFO);
    }

    bool enabled(LogLevel lvl) const {
        return lvl >= level_.load(std::memory_order_relaxed);
    }

    void log(LogLevel lvl, const std::string& msg) {
        if (!enabled(lvl)) return;
        const char* tag = lvlTag(lvl);
        const auto now = std::chrono::steady_clock::now();
        std::string out;
        {
            std::lock_guard<std::mutex> lock(mtx_);
            buf_.append("[");
            buf_.append(tag);
            buf_.append("] ");
            buf_.append(msg);
            buf_.push_back('\n');

            // 批量写管道：旧实现每行都 fprintf + fflush，且在全局锁内等待
            // 管道/界面消费；界面渲染慢时管道写满会阻塞持锁线程，进而把
            // 整个转换流水线卡死。这里改为缓冲后换出写，不持 mtx_ 做 I/O，
            // WARN/ERROR 立即写出保证错误及时可见。
            const bool urgent = (lvl >= LogLevel::WARN);
            const bool bySize = (buf_.size() >= kFlushBytes);
            const bool byTime =
                (now - lastFlush_) >= std::chrono::milliseconds(100);
            if (urgent || bySize || byTime) {
                out.swap(buf_);
                lastFlush_ = now;
            }
        }
        if (!out.empty()) writeOut(out);
    }

    void flush() {
        std::string out;
        {
            std::lock_guard<std::mutex> lock(mtx_);
            out.swap(buf_);
        }
        if (!out.empty()) writeOut(out);
    }

    void info (const std::string& m) { log(LogLevel::INFO,  m); }
    void warn (const std::string& m) { log(LogLevel::WARN,  m); }
    void error(const std::string& m) { log(LogLevel::ERROR, m); }
    void debug(const std::string& m) { log(LogLevel::DEBUG, m); }

private:
    Logger() : lastFlush_(std::chrono::steady_clock::now()) {}
    ~Logger() { flush(); }

    void writeOut(const std::string& data) {
        std::lock_guard<std::mutex> ioLock(ioMtx_);
        std::fwrite(data.data(), 1, data.size(), stdout);
        std::fflush(stdout);
    }

    static constexpr size_t kFlushBytes = 64 * 1024;
    std::atomic<LogLevel> level_{LogLevel::INFO};
    std::mutex mtx_;
    std::mutex ioMtx_;
    std::string buf_;
    std::chrono::steady_clock::time_point lastFlush_;

    const char* lvlTag(LogLevel l) {
        switch(l) {
            case LogLevel::DEBUG: return "DEBUG";
            case LogLevel::INFO:  return "INFO ";
            case LogLevel::WARN:  return "WARN ";
            case LogLevel::ERROR: return "ERROR";
        }
        return "?    ";
    }
};

// 全局便捷宏：先判断级别，避免 DEBUG 关闭时仍构造拼接字符串。
#define LOG_INFO(msg)                                                          \
    do {                                                                       \
        if (Logger::instance().enabled(LogLevel::INFO))                        \
            Logger::instance().info(msg);                                      \
    } while (0)
#define LOG_WARN(msg)                                                          \
    do {                                                                       \
        if (Logger::instance().enabled(LogLevel::WARN))                        \
            Logger::instance().warn(msg);                                      \
    } while (0)
#define LOG_ERROR(msg)                                                         \
    do {                                                                       \
        if (Logger::instance().enabled(LogLevel::ERROR))                       \
            Logger::instance().error(msg);                                     \
    } while (0)
#define LOG_DEBUG(msg)                                                         \
    do {                                                                       \
        if (Logger::instance().enabled(LogLevel::DEBUG))                       \
            Logger::instance().debug(msg);                                     \
    } while (0)
