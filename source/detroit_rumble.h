// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include <cstdint>
// Do not replay commands issued before controller replacement or focus loss.
struct DetroitRumbleGate {
    struct Output { bool apply; uint8_t small,large; };
    uint32_t seen=0;
    bool active=false;
    Output update(uint32_t command,bool allowed,bool changed) noexcept {
        if(!allowed||changed){
            bool stop=active||changed;
            active=false;seen=command;
            return {stop,0,0};
        }
        if(command==seen)return {false,0,0};
        seen=command;
        uint8_t small=static_cast<uint8_t>(command),large=static_cast<uint8_t>(command>>8);
        active=small||large;
        return {true,small,large};
    }
};
