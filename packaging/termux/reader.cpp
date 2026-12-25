// SPDX-License-Identifier: GPL-3.0-or-later
// Termux kiwix-serve 3.8.2 can silently ignore --port. Configure libkiwix
// directly so Terra can choose the listener and pass just the selected files.
#include <kiwix/library.h>
#include <kiwix/manager.h>
#include <kiwix/name_mapper.h>
#include <kiwix/server.h>
#include <csignal>
#include <iostream>
#include <memory>
#include <string>
#include <unistd.h>

static volatile std::sig_atomic_t stopping = 0;
static void stop(int) { stopping = 1; }

int main(int argc, char** argv) try {
    if (argc < 5) return 2;
    const auto parent = getppid();
    const std::string address = argv[1];
    const int port = std::stoi(argv[2]);
    const int threads = std::stoi(argv[3]);
    if (port < 1 || port > 65535 || threads < 1 || threads > 16) return 2;

    auto library = kiwix::Library::create();
    kiwix::Manager manager(library);
    int loaded = 0;
    for (int i = 4; i < argc; ++i) {
        if (manager.addBookFromPath(argv[i])) ++loaded;
        else std::cerr << "Skipping invalid archive: " << argv[i] << '\n';
    }
    if (!loaded) return 1;

    auto names = std::make_shared<kiwix::UpdatableNameMapper>(library, false);
    kiwix::Server server(library, names);
    if (address == "ipv4") server.setIpMode(kiwix::IpMode::IPV4);
    else if (address == "127.0.0.1") server.setAddress(address);
    else return 2;
    server.setPort(port);
    server.setNbThreads(threads);
    std::signal(SIGINT, stop);
    std::signal(SIGTERM, stop);
    if (server.getPort() != port || !server.start()) return 1;
    while (!stopping && getppid() == parent) sleep(1);
    server.stop();
    return 0;
} catch (const std::exception& e) {
    std::cerr << "Kiwix: " << e.what() << '\n';
    return 1;
}
