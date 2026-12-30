package com.sunnypatel.sunnify

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Whether the phone is online, for as long as it is open. Going from Wi-Fi to mobile data is no loss. */
class Connection(context: Context) : ConnectivityManager.NetworkCallback(), AutoCloseable {
    private val manager = context.getSystemService(ConnectivityManager::class.java)
    private val _online = MutableStateFlow(manager.activeNetwork != null)
    val online = _online.asStateFlow()

    /** Set when the network went away, until somebody takes it back. */
    @Volatile
    var dropped = false

    /** What YouTube sees the phone on. A VPN also names the connection under it. */
    val via: String
        get() {
            val now = manager.getNetworkCapabilities(manager.activeNetwork) ?: return "no network"
            return KINDS.filterKeys(now::hasTransport).values.joinToString(" and ").ifEmpty { "another network" }
        }

    init {
        manager.registerDefaultNetworkCallback(this)
    }

    override fun onAvailable(network: Network) {
        _online.value = true
    }

    override fun onLost(network: Network) {
        _online.value = false
        dropped = true
    }

    override fun close() = manager.unregisterNetworkCallback(this)

    private companion object {
        val KINDS = mapOf(
            NetworkCapabilities.TRANSPORT_VPN to "a VPN",
            NetworkCapabilities.TRANSPORT_WIFI to "Wi-Fi",
            NetworkCapabilities.TRANSPORT_CELLULAR to "mobile data",
            NetworkCapabilities.TRANSPORT_ETHERNET to "a cable",
        )
    }
}
